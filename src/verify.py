"""
Pre-export checks: environment, token, API access (read-only) and vault.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from src.api.client import AsanaApiClient, AsanaApiError, AsanaAuthError


class VerificationChecklist:
    """Run pre-export verification checks."""
    
    def __init__(self):
        self.checks_passed = 0
        self.checks_failed = 0
        self.warnings = 0
    
    def header(self, text):
        """Print section header."""
        print("\n" + "="*60)
        print(f"  {text}")
        print("="*60)
    
    def success(self, text):
        """Print success message."""
        print(f"✅ {text}")
        self.checks_passed += 1
    
    def error(self, text):
        """Print error message."""
        print(f"❌ {text}")
        self.checks_failed += 1
    
    def warning(self, text):
        """Print warning message."""
        print(f"⚠️  {text}")
        self.warnings += 1
    
    def info(self, text):
        """Print info message."""
        print(f"ℹ️  {text}")
    
    def check_python(self):
        """Check Python version."""
        self.header("1. Python Environment")
        
        version = sys.version_info
        print(f"Python version: {version.major}.{version.minor}.{version.micro}")
        
        if (version.major, version.minor) >= (3, 11):
            self.success(f"Python {version.major}.{version.minor} supported")
        else:
            self.error(f"Python {version.major}.{version.minor} too old (3.11+ required)")
            return False
        
        return True
    
    def check_dependencies(self):
        """Check required packages."""
        self.header("2. Dependencies")
        
        required = ["requests", "yaml"]
        optional = ["dotenv"]
        
        all_ok = True
        
        for package in required:
            try:
                __import__(package)
                self.success(f"{package} installed")
            except ImportError:
                self.error(f"{package} NOT installed (required)")
                self.info(f"  Fix: pip install {package}")
                all_ok = False
        
        for package in optional:
            try:
                __import__(package)
                self.success(f"{package} installed (optional)")
            except ImportError:
                self.warning(f"{package} not installed (optional)")
                self.info(f"  For .env support: pip install python-dotenv")
        
        return all_ok
    
    def check_asana_token(self, token):
        """Check that a token is configured (its value is never printed)."""
        self.header("3. Asana Token")
        if not token:
            self.error("ASANA_TOKEN not set")
            self.info("  Set environment variable: export ASANA_TOKEN=your_token")
            self.info("  Or create .env file with: ASANA_TOKEN=your_token")
            return False
        self.success(f"Token configured (length: {len(token)} chars)")
        return True

    def check_api(self, token):
        """Check authentication and workspaces (GET requests only)."""
        self.header("4. Asana API")
        api = AsanaApiClient(token)
        try:
            user = api.get_user_info()
            self.success(f"Successfully authenticated as: {user.get('name', 'Unknown')}")
            workspaces = user.get("workspaces") or []
            if not workspaces:
                self.error("No workspace found")
                return False
            for workspace in workspaces:
                self.info(f"  Workspace: {workspace.get('name')} ({workspace.get('gid')})")
            if len(workspaces) > 1:
                self.warning("Several workspaces: export needs --workspace")
            else:
                projects = api.get_projects()
                self.success(f"Found {len(projects)} projects")
        except AsanaAuthError:
            self.error("Invalid token (401 Unauthorized)")
            return False
        except AsanaApiError as exc:
            self.error(f"API error: {exc}")
            return False
        return True

    def check_vault_path(self, vault_path=None):
        """Check vault output path."""
        self.header("6. Vault Configuration")
        
        if not vault_path:
            self.warning("No vault path specified (will use current directory)")
            return True
        
        vault_path = Path(vault_path).expanduser()
        
        if vault_path.exists():
            self.success(f"Vault path exists: {vault_path}")
            
            # Check if directory is writable
            if os.access(vault_path, os.W_OK):
                self.success("Vault path is writable")
            else:
                self.error("Vault path is not writable")
                return False
            
            # Check for existing state
            state_file = vault_path / ".asana_export_state.json"
            if state_file.exists():
                self.info(f"Existing state file found (incremental backup)")
                try:
                    with open(state_file) as f:
                        state = json.load(f)
                    exported_count = len(state.get("exported_tasks", {}))
                    self.info(f"  Previously exported: {exported_count} tasks")
                except:
                    pass
        else:
            try:
                vault_path.mkdir(parents=True, exist_ok=True)
                self.success(f"Created vault path: {vault_path}")
            except Exception as e:
                self.error(f"Cannot create vault path: {e}")
                return False
        
        return True
    
    def check_disk_space(self, vault_path=None):
        """Check available disk space."""
        self.header("7. Disk Space")
        
        if not vault_path:
            vault_path = Path.cwd()
        else:
            vault_path = Path(vault_path).expanduser()
        
        try:
            stat = os.statvfs(str(vault_path))
            free_bytes = stat.f_bavail * stat.f_frsize
            free_gb = free_bytes / (1024**3)
            
            if free_gb > 1:
                self.success(f"Sufficient disk space: {free_gb:.2f} GB free")
            elif free_gb > 0.1:
                self.warning(f"Low disk space: {free_gb:.2f} GB free")
            else:
                self.error(f"Insufficient disk space: {free_gb:.2f} GB")
                return False
        
        except Exception as e:
            self.warning(f"Could not check disk space: {e}")
        
        return True
    
    def check_git(self):
        """Check Git setup for version control."""
        self.header("8. Git Setup (Optional)")
        
        try:
            result = subprocess.run(
                ["git", "--version"],
                capture_output=True,
                text=True
            )
            if result.returncode == 0:
                self.success(f"Git installed: {result.stdout.strip()}")
            else:
                self.warning("Git not found (recommended for backups)")
        except:
            self.warning("Git not found (recommended for backups)")
    
    def print_summary(self):
        """Print verification summary."""
        self.header("Verification Summary")
        
        total = self.checks_passed + self.checks_failed
        
        print(f"✅ Passed:  {self.checks_passed}/{total}")
        if self.checks_failed > 0:
            print(f"❌ Failed:  {self.checks_failed}/{total}")
        if self.warnings > 0:
            print(f"⚠️  Warnings: {self.warnings}")
        
        print()
        
        if self.checks_failed == 0:
            print("🎉 All checks passed! Ready to export.")
            return True
        else:
            print("⚠️  Please fix the errors above before running export.")
            return False
    
    def run_all_checks(self, token=None, vault_path=None):
        """Run all verification checks."""
        print("\n")
        print("╔" + "═"*58 + "╗")
        print("║" + " "*58 + "║")
        print("║" + "  Asana → Obsidian Export - Verification Checklist".center(58) + "║")
        print("║" + " "*58 + "║")
        print("╚" + "═"*58 + "╝")
        
        # Run checks
        if not self.check_python():
            return False
        
        if not self.check_dependencies():
            return False
        
        if not self.check_asana_token(token):
            return False
        
        if not self.check_api(token):
            return False
        
        if not self.check_vault_path(vault_path):
            return False
        
        if not self.check_disk_space(vault_path):
            return False
        
        self.check_git()
        
        # Print summary
        success = self.print_summary()
        
        return success


def run_checks(token=None, vault_path=None) -> bool:
    """Run all checks and return ``True`` if the export can start."""
    return VerificationChecklist().run_all_checks(token=token, vault_path=vault_path)
