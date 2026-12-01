# Source from Bash or Git Bash to test after a successful pull in this clone.
_ssp_pull_test_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P) || return

git() {
    command git "$@" || return "$?"
    if [[ ${1:-} != pull ]]; then
        return 0
    fi

    local root
    root=$(command git rev-parse --show-toplevel 2>/dev/null) || return 0
    if [[ "$root" -ef "$_ssp_pull_test_root" ]]; then
        (cd -- "$root" && "${SSP_TEST_PYTHON:-python}" -m unittest discover -s tests -v)
    fi
}
