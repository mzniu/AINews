import json
import os
import re

import requests

from src.utils.config import Config
from src.utils.paths import load_runtime_dotenv

load_runtime_dotenv()
KEY = os.environ["TIKHUB_API_KEY"]
H = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}
SHARE = "https://weixin.qq.com/sph/Aahlx5sYqS"

r = requests.post(
    "https://api.tikhub.io/api/v1/wechat_channels/v2/fetch_video_detail",
    headers=H,
    json={"share_url": SHARE, "raw": True},
    timeout=90,
)
text = json.dumps(r.json(), ensure_ascii=False)
urls = set(re.findall(r"https?://[^\"\\]+stodownload[^\"\\]+", text))
print("stodownload url count", len(urls))
ua = {"User-Agent": Config.USER_AGENT, "Referer": "https://channels.weixin.qq.com/"}
for u in sorted(urls, key=len, reverse=True)[:10]:
    try:
        hh = requests.head(u, headers=ua, timeout=20, allow_redirects=True)
        cl = hh.headers.get("content-length")
    except requests.RequestException:
        cl = "err"
    print("cl", cl, "len", len(u), u[:120])

sizes = re.findall(r'"fileSize":\s*(\d+)', text)
print("fileSize values", sorted(set(sizes), key=int, reverse=True)[:10])
