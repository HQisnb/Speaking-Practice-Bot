"""启动脚本：读取 .env 的 HOST/PORT/TLS 配置，一条命令在电脑和手机上使用。

用法：
    python run.py            # 按默认配置启动（配置了证书则自动启用 HTTPS）
    python run.py --no-tls   # 强制关闭 HTTPS（仅本机调试用）

手机访问需要 HTTPS（麦克风权限要求安全上下文）。首次使用先运行：python make_cert.py
"""

import sys

import uvicorn

from app.config import Settings


def main() -> None:
    settings = Settings()
    kwargs: dict = {"app": "app.main:app", "host": settings.host, "port": settings.port}
    use_tls = "--no-tls" not in sys.argv and settings.tls_certfile and settings.tls_keyfile
    if use_tls:
        kwargs.update(ssl_certfile=settings.tls_certfile_path, ssl_keyfile=settings.tls_keyfile_path)
        print(f"HTTPS 已启用：https://{settings.host}:{settings.port}")
        print("浏览器提示“不安全”属正常（自签名证书），点「高级 → 继续访问」即可；iPhone 需先安装证书描述文件。")
    else:
        print(f"HTTP：http://{settings.host}:{settings.port}（未启用 HTTPS，手机浏览器将无法使用麦克风）")
    uvicorn.run(**kwargs)


if __name__ == "__main__":
    main()
