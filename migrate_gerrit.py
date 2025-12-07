import argparse
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from dataclasses import dataclass
from typing import List, Optional

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

try:
    import requests
    from requests.auth import HTTPDigestAuth, HTTPBasicAuth
except ImportError:
    logger.error("The 'requests' library is required. Please install it using 'pip install requests'.")
    sys.exit(1)

@dataclass
class GerritServer:
    url: str
    username: str
    password: str

    @property
    def auth(self):
        # Gerrit usually supports Digest or Basic. 
        # Requests handles Basic by default with verify=True, but let's be explicit if needed.
        # Often Digest is used for HTTP password.
        return HTTPDigestAuth(self.username, self.password)

def get_projects(server: GerritServer, project_filter: Optional[str] = None) -> List[str]:
    """Fetches a list of projects from the Gerrit server."""
    api_url = urllib.parse.urljoin(server.url, "a/projects/")
    params = {}
    if project_filter:
         params['p'] = project_filter
    
    # 'a/' prefix usually denotes authenticated access in Gerrit
    logger.info(f"Fetching projects from {api_url}")
    try:
        response = requests.get(api_url, auth=server.auth, params=params)
        response.raise_for_status()
        
        # Gerrit API returns a magic prefix line ")]}'" intended to prevent XSS.
        content = response.text
        if content.startswith(")]}'"):
            content = content[4:]
        
        import json
        projects_map = json.loads(content)
        return list(projects_map.keys())
    except Exception as e:
        logger.error(f"Failed to list projects from {server.url}: {e}")
        sys.exit(1)

def project_exists(server: GerritServer, project_name: str) -> bool:
    """Checks if a project exists on the destination server."""
    encoded_name = urllib.parse.quote(project_name, safe='')
    api_url = urllib.parse.urljoin(server.url, f"a/projects/{encoded_name}")
    
    response = requests.get(api_url, auth=server.auth)
    return response.status_code == 200

def create_project(server: GerritServer, project_name: str, parent: str = "All-Projects"):
    """Creates a project on the destination Gerrit server."""
    encoded_name = urllib.parse.quote(project_name, safe='')
    api_url = urllib.parse.urljoin(server.url, f"a/projects/{encoded_name}")
    
    payload = {
        "create_empty_commit": "true",
        "parent": parent
    }
    
    logger.info(f"Creating project '{project_name}' on {server.url}")
    try:
        response = requests.put(api_url, auth=server.auth, json=payload)
        # 201 Created is success. 409 Conflict means it likely exists (though we checked).
        if response.status_code == 201:
            logger.info(f"Project '{project_name}' created successfully.")
        elif response.status_code == 409:
             logger.warning(f"Project '{project_name}' already exists (unexpectedly).")
        else:
            logger.error(f"Failed to create project: {response.text}")
            response.raise_for_status()
            
    except Exception as e:
        logger.error(f"Error creating project {project_name}: {e}")
        sys.exit(1)

def mirror_sync(source_project: str, dest_project: str, source: GerritServer, dest: GerritServer, work_dir: str):
    """Clones from source and mirrors to destination."""
    
    # Construct git URLs with auth embedded or rely on .netrc
    def get_git_url(server: GerritServer, project: str) -> str:
        # Removing scheme to inject auth
        parsed = urllib.parse.urlparse(server.url)
        # user:pass@netloc
        netloc = f"{urllib.parse.quote(server.username)}:{urllib.parse.quote(server.password)}@{parsed.netloc}"
        return urllib.parse.urlunparse((parsed.scheme, netloc, project, '', '', ''))

    source_git = get_git_url(source, source_project)
    dest_git = get_git_url(dest, dest_project)

    logger.info(f"Migrating {source_project} -> {dest_project}...")
    
    # Use source project name for local dir structure, but it doesn't strictly matter as long as key is unique
    # If we have multiple sources mapping to same dest or vice versa, we should use a unique ID, 
    # but source_project is safe enough for a temp dir.
    project_dir = os.path.join(work_dir, f"{source_project.replace('/', '_')}.git")
    
    # 1. Clone Mirror
    logger.info("  Cloning...")
    try:
        subprocess.run(
            ["git", "clone", "--mirror", source_git, project_dir],
            check=True,
            capture_output=True, # Hide secrets from stdout
            text=True
        )
    except subprocess.CalledProcessError as e:
        logger.error(f"  Clone failed for {source_project}. Error: {e.stderr}")
        return

    # 2. Push Mirror
    logger.info("  Pushing...")
    try:
        subprocess.run(
            ["git", "push", "--mirror", dest_git],
            cwd=project_dir,
            check=True,
            capture_output=True,
            text=True
        )
        logger.info(f"  Successfully migrated {source_project} to {dest_project}")
    except subprocess.CalledProcessError as e:
        logger.error(f"  Push failed for {dest_project}. Error: {e.stderr}")

def main():
    parser = argparse.ArgumentParser(description="Migrate Gerrit projects from one server to another.")
    parser.add_argument("--source-url", required=True, help="Source Gerrit URL (e.g. https://gerrit.source.com)")
    parser.add_argument("--dest-url", required=True, help="Destination Gerrit URL")
    
    parser.add_argument("--source-user", required=True, help="Source Username")
    parser.add_argument("--source-password", required=True, help="Source Password/HTTP Token")
    
    parser.add_argument("--dest-user", help="Destination Username (default to --source-user)")
    parser.add_argument("--dest-password", help="Destination Password (default to --source-password)")
    
    parser.add_argument("--filter-prefix", help="Filter projects starting with this prefix (ignored if projects are specified)")
    parser.add_argument("--projects", nargs='+', help="List of specific projects to migrate")
    parser.add_argument("-f", "--project-file", help="File containing list of projects to migrate (one per line, optional 'src dst' format)")
    parser.add_argument("--dry-run", action="store_true", help="List projects but do not migrate")

    args = parser.parse_args()
    
    source_auth = GerritServer(args.source_url.rstrip('/'), args.source_user, args.source_password)
    dest_auth = GerritServer(
        args.dest_url.rstrip('/'), 
        args.dest_user or args.source_user, 
        args.dest_password or args.source_password
    )

    logger.info("Starting migration...")
    
    # List of (src_name, dest_name) tuples
    projects_to_migrate = []
    
    # 1. Determine Project List
    if args.projects:
        # CLI only supports 1:1 mapping (same name) for now, or we could parse "src:dst" but user didn't ask.
        # Assuming CLI list uses same name.
        for p in args.projects:
             projects_to_migrate.append((p, p))
    
    if args.project_file:
        try:
            with open(args.project_file, 'r') as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith('#'):
                        continue
                    parts = line.split()
                    if len(parts) >= 2:
                        projects_to_migrate.append((parts[0], parts[1]))
                    else:
                        projects_to_migrate.append((parts[0], parts[0]))
        except Exception as e:
            logger.error(f"Failed to read project file: {e}")
            sys.exit(1)
            
    # If no specific projects provided, fetch from source
    if not projects_to_migrate:
        logger.info("No specific projects provided. Fetching all projects from source...")
        fetched = get_projects(source_auth, args.filter_prefix)
        projects_to_migrate = [(p, p) for p in fetched]
    else:
        logger.info(f"Targeting {len(projects_to_migrate)} specific projects.")

    logger.info(f"Found {len(projects_to_migrate)} projects to process.")

    if args.dry_run:
        print("Dry Run - Projects to migrate:")
        for src, dst in projects_to_migrate:
            if src == dst:
                print(f" - {src}")
            else:
                print(f" - {src} -> {dst}")
        return

    # 2. Migration Loop
    # Create a temp dir for git operations
    with tempfile.TemporaryDirectory() as temp_dir:
        logger.info(f"Using temporary directory: {temp_dir}")
        
        for src_project, dest_project in projects_to_migrate:
            # Check Destination
            if not project_exists(dest_auth, dest_project):
                create_project(dest_auth, dest_project)
            else:
                logger.info(f"Project {dest_project} already exists on destination. Syncing...")
            
            # Sync
            mirror_sync(src_project, dest_project, source_auth, dest_auth, temp_dir)
            
            # Cleanup specific project dir
            shutil.rmtree(os.path.join(temp_dir, f"{src_project.replace('/', '_')}.git"), ignore_errors=True)
