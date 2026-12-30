"""生成自签名开发证书，让手机浏览器能在局域网内以 HTTPS 访问（麦克风权限要求安全上下文）。

用法：python make_cert.py
产出：certs/dev.crt + certs/dev.key（.gitignore 已忽略 certs/）
SAN 自动包含 localhost、127.0.0.1 和本机所有局域网 IP。
"""

import ipaddress
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
except ImportError:
    raise SystemExit("缺少依赖，请先运行：python -m pip install cryptography")

OUT = Path(__file__).parent / "certs"


def local_ips() -> list[str]:
    ips = {"127.0.0.1"}
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
        ips.add(info[4][0])
    return sorted(ips)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    ips = local_ips()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "AI 语音聊天（开发自签名）")])
    san = x509.SubjectAlternativeName(
        [x509.DNSName("localhost")]
        + [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]
    )
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(san, critical=False)
        .sign(key, hashes.SHA256())
    )

    (OUT / "dev.key").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    (OUT / "dev.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    print(f"已生成 {OUT / 'dev.crt'} 和 {OUT / 'dev.key'}，包含的地址：{ips}")
    print("iPhone 首次使用需安装描述文件：手机浏览器打开 http://<电脑IP>:<端口>/certs/dev.crt 下载并安装，"
          "再到 设置 → 通用 → VPN 与设备管理 中信任该证书。")


if __name__ == "__main__":
    main()
