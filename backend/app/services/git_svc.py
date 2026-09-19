"""Local git metadata for generated workspaces (no remote push unless GitHub is configured)."""

from pathlib import Path

from git import Repo
from git.exc import InvalidGitRepositoryError


class GitService:
    def ensure_repo(self, path: Path) -> str:
        try:
            repo = Repo(path)
        except InvalidGitRepositoryError:
            repo = Repo.init(path)
        return str(repo.git_dir)

    def commit_all(self, path: Path, message: str) -> str | None:
        try:
            repo = Repo(path)
        except InvalidGitRepositoryError:
            repo = Repo.init(path)
        repo.git.add(A=True)
        if not repo.index.entries:
            return None
        try:
            dirty = repo.is_dirty() or bool(repo.untracked_files)
            has_head = repo.head.is_valid()
        except Exception:
            dirty, has_head = True, False
        if has_head and not dirty:
            return None
        commit = repo.index.commit(message)
        return commit.hexsha


git_service = GitService()
