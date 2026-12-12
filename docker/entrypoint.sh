#!/bin/sh
# Starts MsgFlock as the unprivileged msgflock user.
#
# When the container starts as root (the default), this first makes sure the
# folders MsgFlock writes to belong to that user, so bind-mounted host folders
# owned by root work without a manual chown. PUID and PGID change the user's
# ids to match a host account. When the container is started as another user
# (docker --user, Kubernetes runAsUser), it only checks and explains.
set -e

DATA_DIR="${MSGFLOCK_WEB_DATA:-/data}"
APP_USER=msgflock

DEFAULT_CONFIG=/config/msgflock.conf
LEGACY_CONFIG=/etc/msgflock.conf

# The configuration file: the last argument that looks like a path.
config_file=""
for arg in "$@"; do
    case "$arg" in
        /*) config_file="$arg" ;;
    esac
done

# The image's default is /config/msgflock.conf. Setups that still mount a
# single file at /etc/msgflock.conf (the old default) keep working: when the
# default file doesn't exist and that one does, use it instead.
if [ "$config_file" = "$DEFAULT_CONFIG" ] && [ ! -e "$DEFAULT_CONFIG" ] \
        && [ -f "$LEGACY_CONFIG" ]; then
    for arg in "$@"; do
        shift
        if [ "$arg" = "$DEFAULT_CONFIG" ]; then
            set -- "$@" "$LEGACY_CONFIG"
        else
            set -- "$@" "$arg"
        fi
    done
    config_file="$LEGACY_CONFIG"
    echo "msgflock: using $LEGACY_CONFIG because $DEFAULT_CONFIG does not" \
         "exist; mount a folder at /config instead so saved changes are seen"
fi

if [ "$(id -u)" = "0" ]; then
    if [ -n "${PGID:-}" ] && [ "$PGID" != "$(id -g $APP_USER)" ]; then
        groupmod -o -g "$PGID" $APP_USER
    fi
    if [ -n "${PUID:-}" ] && [ "$PUID" != "$(id -u $APP_USER)" ]; then
        usermod -o -u "$PUID" $APP_USER
    fi
    uid="$(id -u $APP_USER)"
    gid="$(id -g $APP_USER)"
    chown "$uid:$gid" /home/$APP_USER

    fix_owner() {
        # Only touch a path that exists and isn't already owned by the user,
        # so a large folder isn't walked again on every start. Read-only
        # mounts are left alone.
        [ -e "$1" ] || return 0
        if [ "$(stat -c %u "$1")" != "$uid" ]; then
            if err="$(chown -R "$uid:$gid" "$1" 2>&1)"; then
                echo "msgflock: gave $1 to uid $uid (gid $gid)"
            elif echo "$err" | grep -q "Read-only"; then
                :  # mounted read-only on purpose
            else
                echo "msgflock: could not change the owner of $1; if MsgFlock" \
                     "can't write to it, run on the host: chown -R $uid:$gid <folder>" >&2
            fi
        fi
    }

    mkdir -p "$DATA_DIR"
    fix_owner "$DATA_DIR"
    fix_owner /config
    if [ -n "$config_file" ]; then
        case "$config_file" in
            /config/*) ;;
            *) fix_owner "$config_file" ;;
        esac
    fi
    exec setpriv --reuid="$uid" --regid="$gid" --init-groups \
        env HOME=/home/$APP_USER msgflock "$@"
fi

# Started as a non-root user: say plainly what to fix if /data isn't writable.
if [ -d "$DATA_DIR" ] && [ ! -w "$DATA_DIR" ]; then
    echo "msgflock: $DATA_DIR is not writable by uid $(id -u). Run on the" \
         "host: chown -R $(id -u):$(id -g) <the folder mounted at $DATA_DIR>," \
         "or start the container as root and it will fix this itself." >&2
fi
exec msgflock "$@"
