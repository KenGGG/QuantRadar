"""Set or rotate the LAN administrator password in a local runtime."""
from getpass import getpass
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from quantradar2.auth import set_admin_password
from quantradar2.runtime import Runtime


if __name__ == "__main__":
    if "QUANTRADAR2_ADMIN_PASSWORD" in os.environ:
        raise SystemExit("环境变量正在指定密码，请先取消 QUANTRADAR2_ADMIN_PASSWORD。")
    password = getpass("新管理员密码（不回显） ")
    if not password.strip() or password != getpass("再次输入密码 "):
        raise SystemExit("密码为空或输入不一致，未更改。")
    set_admin_password(Runtime.from_env(), password)
    print("已保存本机密码校验值。重启服务后生效，原有登录会话将失效。")
