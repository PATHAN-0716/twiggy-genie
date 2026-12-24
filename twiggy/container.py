"""Start the packaged service, dropping privileges after a root-owned volume mount."""

import os
import sys


def main():
    if os.getuid() == 0:
        import pwd

        user = pwd.getpwnam("genie")
        os.chown("/data", user.pw_uid, user.pw_gid)
        os.setgroups([])
        os.setgid(user.pw_gid)
        os.setuid(user.pw_uid)
    os.execv(
        sys.executable,
        [
            sys.executable,
            "-m",
            "uvicorn",
            "twiggy.main:app",
            "--host",
            "0.0.0.0",
            "--port",
            os.environ.get("PORT", "8000"),
            "--workers",
            "1",
        ],
    )


if __name__ == "__main__":
    main()
