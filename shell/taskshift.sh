# Optional shortcuts for Bash and Zsh. Source this file from your shell profile.
taskshift_preview() { command taskshift --dry-run "$@"; }
taskshift_save() { command taskshift --policy economy "$@"; }
taskshift_usage() { command taskshift --stats today "$@"; }
