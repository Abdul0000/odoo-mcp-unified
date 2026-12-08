"""MCP dispatch for repository and Git operations."""

import asyncio

from fastapi import HTTPException

from ..schemas import (
    BaseProjectRequest,
    GitCommitRequest,
    GitDiffRequest,
    GitPushRequest,
    RepoAtomicPatchRequest,
    RepoCleanPycRequest,
    RepoCustomModulesRequest,
    RepoDeleteRequest,
    RepoListRequest,
    RepoPatchRequest,
    RepoPrepareRequest,
    RepoReadRangeRequest,
    RepoReadRequest,
    RepoSearchRequest,
    RepoWriteManyAtomicRequest,
    RepoWriteManyFastSafeRequest,
    RepoWriteManySmartRequest,
    RepoWriteRequest,
)
from ..services.git_service import GitService
from ..services.repo_service import RepoService
from .git import git_commit, git_push
from .repo import (
    repo_apply_patch,
    repo_apply_patch_atomic,
    repo_clean_pyc,
    repo_custom_modules,
    repo_delete,
    repo_prepare,
    repo_write,
    repo_write_many_atomic,
    repo_write_many_fast_safe,
    repo_write_many_smart,
)


async def dispatch_repository(name: str, args: dict) -> object:
    if name == "repo.prepare":
        return await asyncio.to_thread(lambda: repo_prepare(RepoPrepareRequest.model_validate(args)))
    if name == "repo.list_custom_modules":
        return await asyncio.to_thread(lambda: repo_custom_modules(RepoCustomModulesRequest.model_validate(args)))
    if name == "repo.list":
        req = RepoListRequest.model_validate(args)
        return await asyncio.to_thread(lambda: RepoService().list_files(req.project_path, req.relative_path, req.max_depth, req.max_items))
    if name == "repo.read":
        req = RepoReadRequest.model_validate(args)
        return await asyncio.to_thread(lambda: RepoService().read_file(req.project_path, req.relative_path, req.max_bytes))
    if name == "repo.read_range":
        req = RepoReadRangeRequest.model_validate(args)
        return await asyncio.to_thread(lambda: RepoService().read_range(req.project_path, req.relative_path, req.start_line, req.max_lines))
    if name == "repo.search":
        req = RepoSearchRequest.model_validate(args)
        return await asyncio.to_thread(lambda: RepoService().search(req.project_path, req.pattern, req.relative_path, req.max_matches, req.context_lines, req.regex))
    if name == "repo.write":
        return await asyncio.to_thread(lambda: repo_write(RepoWriteRequest.model_validate(args)))
    if name == "repo.write_many_smart":
        return await asyncio.to_thread(lambda: repo_write_many_smart(RepoWriteManySmartRequest.model_validate(args)))
    if name == "repo.write_many_fast_safe":
        return await asyncio.to_thread(lambda: repo_write_many_fast_safe(RepoWriteManyFastSafeRequest.model_validate(args)))
    if name == "repo.write_many_atomic":
        return await asyncio.to_thread(lambda: repo_write_many_atomic(RepoWriteManyAtomicRequest.model_validate(args)))
    if name == "repo.delete":
        return await asyncio.to_thread(lambda: repo_delete(RepoDeleteRequest.model_validate(args)))
    if name == "repo.apply_patch":
        return await asyncio.to_thread(lambda: repo_apply_patch(RepoPatchRequest.model_validate(args)))
    if name == "repo.apply_patch_atomic":
        return await asyncio.to_thread(lambda: repo_apply_patch_atomic(RepoAtomicPatchRequest.model_validate(args)))
    if name == "repo.clean_pyc":
        return await asyncio.to_thread(lambda: repo_clean_pyc(RepoCleanPycRequest.model_validate(args)))
    if name == "git.status":
        req = BaseProjectRequest.model_validate(args)
        return await asyncio.to_thread(lambda: GitService().status(req.project_path))
    if name == "git.current_branch":
        req = BaseProjectRequest.model_validate(args)
        return await asyncio.to_thread(lambda: GitService().current_branch(req.project_path))
    if name == "git.diff":
        req = GitDiffRequest.model_validate(args)
        return await asyncio.to_thread(lambda: GitService().diff(req.project_path, req.staged, req.timeout_seconds))
    if name == "git.commit":
        return await asyncio.to_thread(lambda: git_commit(GitCommitRequest.model_validate(args)))
    if name == "git.push":
        return await asyncio.to_thread(lambda: git_push(GitPushRequest.model_validate(args)))
    raise HTTPException(status_code=404, detail=f"Unknown tool: {name}")
