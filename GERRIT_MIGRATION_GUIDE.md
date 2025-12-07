# Gerrit Migration Script Walkthrough

I have created a Python script `migrate_gerrit.py` to automate the migration of specific projects between Gerrit servers, and `generate_test_data.py` to create dummy projects for testing.

## Prerequisites
- **Python 3.x**
- **Git** installed and known to the system.
- **Requests** library: `pip install requests`

## Tools

### 1. Migration Script (`migrate_gerrit.py`)

#### Key Features
- **Project Selection**: Migrate specific projects via list (`--projects`) or file (`-f`).
- **Project Renaming**: Rename projects during migration using `src dst` format in the file.
- **Flexible Auth**: Supports different credentials for source and destination servers.
- **Destination Check**: Creates projects on the destination if they don't exist.
- **Mirror Sync**: Uses `git clone --mirror` and `git push --mirror` to transfer all refs.

#### Usage
Migrate projects from file:
```bash
python3 migrate_gerrit.py \
  --source-url https://source.example.com \
  --source-user sourceUser --source-password sourceToken \
  --dest-url https://dest.example.com \
  --project-file projects.txt
```

### 2. Test Data Generator (`generate_test_data.py`)
Use this to populate a Gerrit server with dummy projects and commit history to test the migration.

#### Usage
Create 3 projects (`test-repo-1`, `test-repo-2`, `test-repo-3`) with 5 random commits each:

```bash
python3 generate_test_data.py \
  --url https://source.example.com \
  --user myuser \
  --password mytoken \
  --prefix test-repo- \
  --count 3 \
  --commits 5
```
