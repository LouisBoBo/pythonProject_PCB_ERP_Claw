#!/usr/bin/env python3
"""生成 AUTH_USERS 可用的 bcrypt 密码串。

用法:
  PYTHONPATH=src python scripts/hash_password.py 'YourStrongPassword'
  # 输出: bcrypt$2b$12$...
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from api_view.auth import hash_password  # noqa: E402


def main() -> None:
    if len(sys.argv) < 2:
        print("用法: python scripts/hash_password.py '<password>'", file=sys.stderr)
        sys.exit(1)
    plain = sys.argv[1]
    if len(plain) < 8:
        print("[WARN] 密码少于 8 位，生产不建议", file=sys.stderr)
    hashed = hash_password(plain)
    print(hashed)
    print(
        f'\nAUTH_USERS 示例:\n'
        f'[{{"user_id":"Louis","username":"Louis","password":"{hashed}"}}]',
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
