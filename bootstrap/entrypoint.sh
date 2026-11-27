set -eu

# The stock initializer requires a password; the active HBA never permits admin TCP login.
export POSTGRES_PASSWORD="$(od -An -N32 -tx1 /dev/urandom | tr -d '[:space:]')"
exec docker-entrypoint.sh "$@"
