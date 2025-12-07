import argparse
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
from dataclasses import dataclass
import random
import string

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
        return HTTPDigestAuth(self.username, self.password)

def create_project(server: GerritServer, project_name: str):
    """Creates a project on the Gerrit server."""
    encoded_name = urllib.parse.quote(project_name, safe='')
    api_url = urllib.parse.urljoin(server.url, f"a/projects/{encoded_name}")
    
    payload = {
        "create_empty_commit": "true",
        "parent": "All-Projects"
    }
    
    logger.info(f"Creating project '{project_name}' on {server.url}")
    try:
        response = requests.put(api_url, auth=server.auth, json=payload)
        if response.status_code == 201:
            logger.info(f"Project '{project_name}' created successfully.")
        elif response.status_code == 409:
             logger.warning(f"Project '{project_name}' already exists.")
        else:
            logger.error(f"Failed to create project: {response.text}")
            response.raise_for_status()
            
    except Exception as e:
        logger.error(f"Error creating project {project_name}: {e}")
        # Continue mostly, but here maybe we should stop? No, let's try to commit to it if it exists.

def generate_history(server: GerritServer, project_name: str, num_commits: int, work_dir: str):
    """Clones the project, adds commits, and pushes them."""
    
    def get_git_url(srv: GerritServer, proj: str) -> str:
        parsed = urllib.parse.urlparse(srv.url)
        netloc = f"{urllib.parse.quote(srv.username)}:{urllib.parse.quote(srv.password)}@{parsed.netloc}"
        return urllib.parse.urlunparse((parsed.scheme, netloc, proj, '', '', ''))

    git_url = get_git_url(server, project_name)
    project_dir = os.path.join(work_dir, project_name)
    
    # 1. Clone
    logger.info(f"  Cloning {project_name}...")
    try:
        if os.path.exists(project_dir):
            shutil.rmtree(project_dir)
            
        subprocess.run(
            ["git", "clone", git_url, project_dir],
            check=True,
            capture_output=True,
            text=True
        )
    except subprocess.CalledProcessError as e:
        logger.error(f"  Clone failed: {e.stderr}")
        return

    # 2. Make Commits
    logger.info(f"  Generating {num_commits} commits...")
    try:
        # Config identity for this repo
        subprocess.run(["git", "config", "user.email", "testbot@example.com"], cwd=project_dir, check=True)
        subprocess.run(["git", "config", "user.name", "Test Bot"], cwd=project_dir, check=True)

        for i in range(1, num_commits + 1):
            # Create a file change
            filename = f"file_{i}.txt"
            content = ''.join(random.choices(string.ascii_letters + string.digits, k=100))
            
            with open(os.path.join(project_dir, filename), 'w') as f:
                f.write(f"Commit {i}\n{content}\n")
            
            # Git add & commit
            subprocess.run(["git", "add", "."], cwd=project_dir, check=True)
            subprocess.run(
                ["git", "commit", "-m", f"Test commit {i} for {project_name}"],
                cwd=project_dir, 
                check=True,
                capture_output=True # silence commit output
            )
            
        # 3. Push
        logger.info(f"  Pushing to {project_name}...")
        subprocess.run(
            ["git", "push", "origin", "HEAD:refs/heads/master"],
            cwd=project_dir,
            check=True,
            capture_output=True,
            text=True
        )
        logger.info("  Done.")
        
    except subprocess.CalledProcessError as e:
        logger.error(f"  Git operation failed: {e.stderr}")

def main():
    parser = argparse.ArgumentParser(description="Generate test projects and history on Gerrit.")
    parser.add_argument("--url", required=True, help="Gerrit URL")
    parser.add_argument("--user", required=True, help="Gerrit Username")
    parser.add_argument("--password", required=True, help="Gerrit Password/HTTP Token")
    
    parser.add_argument("--prefix", default="test-repo-", help="Prefix for project names")
    parser.add_argument("--count", type=int, default=3, help="Number of projects to create")
    parser.add_argument("--commits", type=int, default=5, help="Number of commits per project")

    args = parser.parse_args()
    
    server = GerritServer(args.url.rstrip('/'), args.user, args.password)
    
    with tempfile.TemporaryDirectory() as temp_dir:
        logger.info(f"Working in {temp_dir}")
        for i in range(1, args.count + 1):
            project_name = f"{args.prefix}{i}"
            logger.info(f"--- Processing {project_name} ({i}/{args.count}) ---")
            
            create_project(server, project_name)
            generate_history(server, project_name, args.commits, temp_dir)

if __name__ == "__main__":
    main()
