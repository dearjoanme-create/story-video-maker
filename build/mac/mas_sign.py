"""Mac App Store 版：簽章、打包成 .pkg、上傳到 App Store Connect（在 GitHub 的雲端 Mac 上執行）。

需要的環境變數（GitHub secrets）：ASC_KEY_ID、ASC_ISSUER_ID、ASC_KEY_P8、APPLE_TEAM_ID。
憑證用 App Store Connect API 自動建立；私鑰加密後存在這個 repo 的「mas-signing」release，下次沿用。

用法：
  python mas_sign.py sign   "<App 路徑>"          # 簽章並做成 dist/StoryVideoMaker-mas.pkg
  python mas_sign.py upload <pkg 路徑> [--validate-only]
  python mas_sign.py testsign "<App 路徑>"        # 只做沙盒測試用的臨時簽章（不需要帳號）
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUNDLE_ID = "com.alab.storyvideomaker"
APP_NAME = "Story Video Maker"
API = "https://api.appstoreconnect.apple.com/v1"
RELEASE_TAG = "mas-signing"
WWDR = "https://www.apple.com/certificateauthority/AppleWWDRCAG3.cer"


def run(cmd, check=True, **kw):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], text=True, capture_output=True, **kw)
    if r.stdout.strip():
        print(r.stdout.strip()[-3000:])
    if r.returncode and check:
        print(r.stderr.strip()[-3000:])
        raise SystemExit(f"指令失敗：{cmd[0]}")
    return r


# ---------- App Store Connect API ----------

def _token():
    import jwt
    now = int(time.time())
    return jwt.encode({"iss": os.environ["ASC_ISSUER_ID"], "iat": now, "exp": now + 1100, "aud": "appstoreconnect-v1"},
                      os.environ["ASC_KEY_P8"].replace("\\n", "\n"), algorithm="ES256",
                      headers={"kid": os.environ["ASC_KEY_ID"], "typ": "JWT"})


def api(method, path, body=None):
    req = urllib.request.Request(path if path.startswith("http") else API + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + _token(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            txt = r.read().decode()
            return r.status, (json.loads(txt) if txt else {})
    except urllib.error.HTTPError as e:
        txt = e.read().decode()
        try:
            return e.code, json.loads(txt)
        except ValueError:
            return e.code, {"raw": txt}


def _errors(r):
    return "; ".join(f"{e.get('title')}: {e.get('detail')}" for e in r.get("errors", [])) or json.dumps(r)[:500]


def ensure_bundle_id():
    st, r = api("GET", f"/bundleIds?filter[identifier]={BUNDLE_ID}&limit=20")
    if st != 200:
        raise SystemExit(f"App Store Connect API 無法使用（{st}）：{_errors(r)}")
    for d in r.get("data", []):
        if d["attributes"]["identifier"] == BUNDLE_ID:
            print("bundle id 已存在：", BUNDLE_ID, d["attributes"].get("platform"))
            return d["id"]
    st, r = api("POST", "/bundleIds", {"data": {"type": "bundleIds", "attributes": {
        "identifier": BUNDLE_ID, "name": "Story Video Maker", "platform": "MAC_OS"}}})
    if st not in (200, 201):
        raise SystemExit(f"建立 bundle id 失敗（{st}）：{_errors(r)}")
    print("已建立 bundle id：", BUNDLE_ID)
    return r["data"]["id"]


# ---------- 憑證（私鑰加密存在 release） ----------

def _pass():
    return hashlib.sha256(("svm-mas|" + os.environ["ASC_KEY_P8"].strip()).encode()).hexdigest()


def _load_saved(work):
    r = run(["gh", "release", "download", RELEASE_TAG, "-p", "signing.enc", "-D", work, "--clobber"], check=False)
    f = Path(work) / "signing.enc"
    if r.returncode or not f.exists():
        return {}
    out = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-pass", "env:SVM_PASS", "-in", f],
                         capture_output=True, env=dict(os.environ, SVM_PASS=_pass()))
    if out.returncode:
        print("舊的簽章資料解不開（可能換了 API 金鑰），重新建立。")
        return {}
    return json.loads(out.stdout)


def _save(work, data):
    f = Path(work) / "signing.json"
    f.write_text(json.dumps(data))
    enc = Path(work) / "signing.enc"
    subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-pass", "env:SVM_PASS", "-in", f, "-out", enc],
                   check=True, env=dict(os.environ, SVM_PASS=_pass()))
    f.unlink()
    if run(["gh", "release", "view", RELEASE_TAG], check=False).returncode:
        run(["gh", "release", "create", RELEASE_TAG, "--title", "Mac App Store 簽章資料（已加密，請勿刪除）",
             "--notes", "自動產生。內容用 ASC_KEY_P8 加密。", "--prerelease"])
    run(["gh", "release", "upload", RELEASE_TAG, enc, "--clobber"])


def _new_cert(work, ctype):
    key = Path(work) / f"{ctype}.key"
    csr = Path(work) / f"{ctype}.csr"
    run(["openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", csr,
         "-subj", "/CN=Story Video Maker CI/emailAddress=ci@example.com"])
    st, r = api("POST", "/certificates", {"data": {"type": "certificates", "attributes": {
        "certificateType": ctype, "csrContent": csr.read_text()}}})
    if st not in (200, 201):
        raise SystemExit(f"建立 {ctype} 憑證失敗（{st}）：{_errors(r)}\n"
                         "如果是數量已達上限，請到 developer.apple.com → Certificates 刪除不用的 Mac 憑證後再跑一次。")
    return {"id": r["data"]["id"], "key": key.read_text(), "cert": r["data"]["attributes"]["certificateContent"]}


def certificates(work):
    saved = _load_saved(work)
    changed = False
    for ctype in ("MAC_APP_DISTRIBUTION", "MAC_INSTALLER_DISTRIBUTION"):
        c = saved.get(ctype)
        if c:
            st, r = api("GET", f"/certificates/{c['id']}")
            if st == 200:
                exp = r["data"]["attributes"].get("expirationDate", "")
                print(f"沿用 {ctype} 憑證（到期 {exp[:10]}）")
                continue
        print(f"建立新的 {ctype} 憑證")
        saved[ctype] = _new_cert(work, ctype)
        changed = True
    if changed:
        _save(work, saved)
    return saved


def keychain(work, saved):
    kc = Path(work) / "svm.keychain-db"
    pw = "svm-ci"
    run(["security", "create-keychain", "-p", pw, kc])
    run(["security", "set-keychain-settings", "-lut", "21600", kc])
    run(["security", "unlock-keychain", "-p", pw, kc])
    cur = run(["security", "list-keychains", "-d", "user"]).stdout.split()
    run(["security", "list-keychains", "-d", "user", "-s", kc] + [c.strip('"') for c in cur])
    wwdr = Path(work) / "wwdr.cer"
    urllib.request.urlretrieve(WWDR, wwdr)
    run(["security", "import", wwdr, "-k", kc], check=False)
    ids = {}
    for ctype, c in saved.items():
        k = Path(work) / f"{ctype}.pem"
        k.write_text(c["key"])
        der = Path(work) / f"{ctype}.cer"
        der.write_bytes(base64.b64decode(c["cert"]))
        crt = Path(work) / f"{ctype}.crt.pem"
        run(["/usr/bin/openssl", "x509", "-inform", "DER", "-in", der, "-out", crt])
        p12 = Path(work) / f"{ctype}.p12"
        # 用系統內建的 LibreSSL 打包，格式 macOS 鑰匙圈一定讀得懂
        run(["/usr/bin/openssl", "pkcs12", "-export", "-inkey", k, "-in", crt, "-out", p12, "-passout", "pass:svm"])
        run(["security", "import", p12, "-k", kc, "-f", "pkcs12", "-P", "svm", "-T", "/usr/bin/codesign",
             "-T", "/usr/bin/productbuild", "-T", "/usr/bin/security"])
        ids[ctype] = hashlib.sha1(der.read_bytes()).hexdigest().upper()
    run(["security", "set-key-partition-list", "-S", "apple-tool:,apple:,codesign:", "-s", "-k", pw, kc])
    run(["security", "find-identity", "-v", kc], check=False)
    return kc, ids


def profile(bundle_res_id, cert_id):
    name = "SVM Mac App Store"
    st, r = api("GET", f"/profiles?filter[name]={urllib.request.quote(name)}&limit=50")
    for d in r.get("data", []) if st == 200 else []:
        api("DELETE", f"/profiles/{d['id']}")
    st, r = api("POST", "/profiles", {"data": {"type": "profiles", "attributes": {"name": name, "profileType": "MAC_APP_STORE"},
                                              "relationships": {
                                                  "bundleId": {"data": {"type": "bundleIds", "id": bundle_res_id}},
                                                  "certificates": {"data": [{"type": "certificates", "id": cert_id}]}}}})
    if st not in (200, 201):
        raise SystemExit(f"建立描述檔失敗（{st}）：{_errors(r)}")
    return base64.b64decode(r["data"]["attributes"]["profileContent"])


# ---------- 簽章 ----------

def _macho(f):
    try:
        with open(f, "rb") as fh:
            m = fh.read(4)
    except OSError:
        return False
    return m in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca")


def _is_executable(f):
    """Mach-O 的檔案類型是「執行檔」（例如 ffmpeg）：要帶沙盒繼承權限。"""
    with open(f, "rb") as fh:
        h = fh.read(4096)
    if h[:4] == b"\xcf\xfa\xed\xfe":
        return int.from_bytes(h[12:16], "little") == 2
    if h[:4] == b"\xca\xfe\xba\xbe":          # 多架構：看第一個架構
        off = int.from_bytes(h[16:20], "big")
        with open(f, "rb") as fh:
            fh.seek(off)
            hh = fh.read(16)
        return hh[:4] == b"\xcf\xfa\xed\xfe" and int.from_bytes(hh[12:16], "little") == 2
    return False


def sign_tree(app, ident, app_ent, inherit_ent, keychain_path=None):
    app = Path(app)
    main = app / "Contents" / "MacOS" / "StoryVideoMaker"
    kc = ["--keychain", keychain_path] if keychain_path else []
    files = [f for f in app.rglob("*") if f.is_file() and not f.is_symlink() and f != main and _macho(f)]
    files.sort(key=lambda f: len(f.parts), reverse=True)
    print(f"要簽章的元件：{len(files)} 個")
    for f in files:
        is_exe = _is_executable(f)
        cmd = ["codesign", "-f", "-s", ident] + kc
        if is_exe:
            cmd += ["--entitlements", inherit_ent]
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True)
        if r.returncode:
            print("codesign 失敗：", f, r.stderr)
            raise SystemExit(1)
    fws = sorted((d for d in app.rglob("*.framework") if d.is_dir() and not d.is_symlink()),
                 key=lambda d: len(d.parts), reverse=True)
    for d in fws:
        run(["codesign", "-f", "-s", ident] + kc + [d])
    run(["codesign", "-f", "-s", ident] + kc + ["--entitlements", app_ent, app])
    run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app])
    run(["codesign", "-d", "--entitlements", ":-", app], check=False)


def cmd_testsign(app):
    """沙盒測試用：臨時（ad-hoc）簽章，帶沙盒權限，不需要開發者帳號。"""
    sign_tree(app, "-", HERE / "mas_test.entitlements", HERE / "mas_inherit.entitlements")


def cmd_sign(app):
    team = os.environ["APPLE_TEAM_ID"].strip()
    work = tempfile.mkdtemp(prefix="svm-mas-")
    bundle_res = ensure_bundle_id()
    saved = certificates(work)
    kc, ids = keychain(work, saved)
    prof = profile(bundle_res, saved["MAC_APP_DISTRIBUTION"]["id"])
    app = Path(app)
    (app / "Contents" / "embedded.provisionprofile").write_bytes(prof)
    ent = Path(work) / "app.entitlements"
    ent.write_text((HERE / "mas_app.entitlements.in").read_text().replace("@TEAM@", team).replace("@BUNDLE@", BUNDLE_ID))
    sign_tree(app, ids["MAC_APP_DISTRIBUTION"], ent, HERE / "mas_inherit.entitlements", str(kc))
    out = HERE.parent / "dist" / "StoryVideoMaker-mas.pkg"
    run(["productbuild", "--component", app, "/Applications", "--sign", ids["MAC_INSTALLER_DISTRIBUTION"],
         "--keychain", kc, out])
    run(["pkgutil", "--check-signature", out], check=False)
    print("PKG", out)


def cmd_upload(pkg, validate_only=False):
    kd = Path.home() / ".appstoreconnect" / "private_keys"
    kd.mkdir(parents=True, exist_ok=True)
    (kd / f"AuthKey_{os.environ['ASC_KEY_ID']}.p8").write_text(os.environ["ASC_KEY_P8"].replace("\\n", "\n").strip() + "\n")
    auth = ["--apiKey", os.environ["ASC_KEY_ID"], "--apiIssuer", os.environ["ASC_ISSUER_ID"]]
    r = run(["xcrun", "altool", "--validate-app", "-f", pkg, "-t", "macos"] + auth + ["--output-format", "normal"], check=False)
    print(r.stderr[-4000:])
    if r.returncode:
        raise SystemExit("驗證沒有通過（訊息如上）")
    if validate_only:
        print("VALIDATE OK")
        return
    r = run(["xcrun", "altool", "--upload-app", "-f", pkg, "-t", "macos"] + auth + ["--output-format", "normal"], check=False)
    print(r.stderr[-4000:])
    if r.returncode:
        raise SystemExit("上傳失敗（訊息如上）")
    print("UPLOAD OK")


if __name__ == "__main__":
    c = sys.argv[1]
    if c == "sign":
        cmd_sign(sys.argv[2])
    elif c == "testsign":
        cmd_testsign(sys.argv[2])
    elif c == "upload":
        cmd_upload(sys.argv[2], "--validate-only" in sys.argv)
    elif c == "bundle":
        ensure_bundle_id()
    else:
        raise SystemExit(__doc__)
