import json, sys
ver, code, url, out = sys.argv[1:5]
json.dump({"package": {"downloadUrl": url},
           ver: {"versionCode": int(code), "changelog": [f"SmartTube {ver} + iOS-стиль (автосборка)"]}},
          open(out, "w"), ensure_ascii=False, indent=2)
