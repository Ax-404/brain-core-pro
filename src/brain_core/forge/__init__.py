"""Couche d'abstraction forge pour brain-core-pro."""

from brain_core.forge.active import (
    DEFAULT_ACTIVE_FORGE,
    FORGE_ACTIVE_ENV_VAR,
    VALID_FORGES,
    InvalidActiveForgeError,
    get_active_forge,
)
from brain_core.forge.author import (
    DEFAULT_ALLOWED_AUTHOR,
    AuthorFilter,
    is_author_allowed,
    resolve_effective_author,
)
from brain_core.forge.gitea import (
    BACKUP_PR_LABEL,
    GiteaBackupForge,
    interpret_gitea_comment,
    interpret_gitea_issue,
)
from brain_core.forge.github import (
    GITHUB_TOKEN_ENV_VAR,
    GitHubForge,
    MissingGitHubTokenError,
    TransportRequest,
)
from brain_core.forge.mapping import (
    find_github_issue_number,
    map_backup_comment_to_github_issue_number,
    map_backup_issue_to_github_number,
)
from brain_core.forge.ports import (
    Forge,
    ForgeComment,
    ForgeError,
    ForgeIssue,
    InvalidPullRequestError,
    PullRequestResult,
    UnsupportedForgeOperationError,
    validate_pull_request_branches,
)
from brain_core.forge.return_copy import (
    CommitProposal,
    OpenPullRequestAction,
    RecreateIssueAction,
    ReturnExecutionResult,
    ReturnPlan,
    SkippedExistingIssue,
    apply_return_plan,
    build_return_plan,
)
from brain_core.forge.sync_key import (
    SYNC_BOT_AUTHOR,
    CommentSyncKey,
    IssueSyncKey,
    PullRequestMetadata,
    parse_comment_sync_key,
    parse_issue_sync_key,
    parse_pr_metadata,
)

__all__ = [
    "AuthorFilter",
    "BACKUP_PR_LABEL",
    "CommentSyncKey",
    "CommitProposal",
    "DEFAULT_ACTIVE_FORGE",
    "DEFAULT_ALLOWED_AUTHOR",
    "FORGE_ACTIVE_ENV_VAR",
    "Forge",
    "ForgeComment",
    "ForgeError",
    "ForgeIssue",
    "GITHUB_TOKEN_ENV_VAR",
    "GitHubForge",
    "GiteaBackupForge",
    "InvalidActiveForgeError",
    "InvalidPullRequestError",
    "IssueSyncKey",
    "MissingGitHubTokenError",
    "OpenPullRequestAction",
    "PullRequestMetadata",
    "PullRequestResult",
    "RecreateIssueAction",
    "ReturnExecutionResult",
    "ReturnPlan",
    "SYNC_BOT_AUTHOR",
    "SkippedExistingIssue",
    "TransportRequest",
    "UnsupportedForgeOperationError",
    "VALID_FORGES",
    "apply_return_plan",
    "build_return_plan",
    "find_github_issue_number",
    "get_active_forge",
    "interpret_gitea_comment",
    "interpret_gitea_issue",
    "is_author_allowed",
    "map_backup_comment_to_github_issue_number",
    "map_backup_issue_to_github_number",
    "parse_comment_sync_key",
    "parse_issue_sync_key",
    "parse_pr_metadata",
    "resolve_effective_author",
    "validate_pull_request_branches",
]
