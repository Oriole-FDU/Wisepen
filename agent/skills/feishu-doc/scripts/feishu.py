#!/usr/bin/env python3
"""feishu.py — Feishu (飞书) cloud-doc reader and editor for the feishu-doc skill.

Stdlib only (no pip installs). Auth: tenant_access_token from a 自建应用.
Use --profile NAME before the command to select a named tenant.

Commands:
  api METHOD PATH [--body-file JSON] [--params-file JSON]
                              invoke a JSON API for authorized reads/edits
  configure                   save a named tenant profile interactively
  check [url] [--edit]         verify credentials and optionally resource access
  resolve <url|token>         resolve a wiki/doc URL to its object type + tokens
  children <url> [--all]      list child nodes of a wiki node
  tree <url> [--depth N]      recursive wiki child listing (default depth 2)
  read <url> [--max-rows N] [--max-records N]
                              print document content as text (auto-detects type)
  blocks <url>                docx structured blocks (text + links + types)
  download <url> [--out P]    download a drive file (pdf/pptx/...) to P
resolve/children/blocks accept --json for raw API JSON output.
"""

import argparse
import getpass
import json
import os
import re
import string
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE_URL = os.environ.get("FEISHU_BASE_URL", "https://open.feishu.cn")
CONFIG_DIR = Path(os.path.expanduser("~")) / ".claude" / "feishu"
DEFAULT_HOST = "hcngjh5z7dky.feishu.cn"
SHARED_HOSTS = {"feishu.cn", "www.feishu.cn", "docs.feishu.cn"}
ACTIVE_PROFILE = "default"
HTTP_TIMEOUT = 30

# Known Feishu error codes -> actionable hints (verified against official docs 2026-07).
ERROR_HINTS = {
    99991661: "请求缺少/带错 Authorization 头（脚本 bug 或 token 为空）",
    99991663: "tenant_access_token 无效或过期：运行同配置的 check --refresh；确认 app_secret 未被重置",
    99991665: "tenant_access_token 格式错误：运行同配置的 check --refresh",
    99991672: "应用缺少该 API 的权限 scope：去开放平台「权限管理」添加该接口要求的读取或编辑权限（需审核的 scope 要创建版本发布并经管理员审批）",
    10003: "请求参数缺失或有误（token 端点常见于 app_id/app_secret 格式错误）：核对 credentials.json",
    10005: "app id unauthorized：核对 app_id 与租户",
    10012: "获取 app_access_token 失败：核对凭据后重试",
    10013: "获取 tenant_access_token 失败：核对凭据后重试",
    20005: "access_token 无效：运行同配置的 check --refresh",
    131005: "not found：知识空间/节点不存在，或应用不是该知识空间成员（member not found）——先按 setup.md 第 4 步把应用(经群)加入知识库成员",
    131006: "permission denied：应用无该资源所需的阅读或编辑权限——检查知识库成员及目标文档应用授权，见 setup.md 第 4 步",
    99991400: "触发限流（docx 读取为 5 QPS/应用）：稍后重试（脚本已自动重试仍失败）",
}


def die(msg, code=1):
    print(f"[feishu.py ERROR] {msg}", file=sys.stderr)
    sys.exit(code)


def profile_dir(profile):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", profile):
        die("配置名只能用小写字母、数字和连字符")
    return CONFIG_DIR if profile == "default" else CONFIG_DIR / "profiles" / profile


def read_profile(profile):
    path = profile_dir(profile) / "credentials.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        die(f"无法读取飞书配置 {path}，请检查文件格式和权限")
    if not isinstance(data, dict):
        die(f"飞书配置 {path} 必须为 JSON 对象")
    return data


def write_private_json(path, data):
    """Replace a credentials or token file atomically with mode 0600."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w",
                                     delete=False) as tmp:
        tmp_path = Path(tmp.name)
        try:
            json.dump(data, tmp, ensure_ascii=False)
            tmp.close()
            tmp_path.replace(path)
        finally:
            tmp_path.unlink(missing_ok=True)


def load_credentials(profile):
    if profile == "default":
        app_id = os.environ.get("FEISHU_APP_ID")
        app_secret = os.environ.get("FEISHU_APP_SECRET")
        if app_id and app_secret:
            return app_id, app_secret
    data = read_profile(profile)
    app_id = data.get("app_id", "")
    app_secret = data.get("app_secret", "")
    if isinstance(app_id, str) and isinstance(app_secret, str):
        app_id, app_secret = app_id.strip(), app_secret.strip()
        if app_id and app_secret and not app_id.startswith("<"):
            return app_id, app_secret
    if profile != "default":
        die(f"缺少 {profile} 的应用凭据。请在本机终端运行 feishu.py --profile {profile} configure")
    die("缺少默认飞书应用凭据。请设置 FEISHU_APP_ID / FEISHU_APP_SECRET，"
        f"或配置 {CONFIG_DIR / 'credentials.json'}。")


def http_json(method, url, headers=None, body=None, retries=3):
    """Call a JSON API; retry on 429/5xx; return parsed JSON."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json; charset=utf-8")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw)  # Feishu returns JSON error bodies
            except json.JSONDecodeError:
                parsed = None
            # Feishu 限流(99991400)随 HTTP 400 返回，也需要重试
            rate_limited = parsed is not None and parsed.get("code") == 99991400
            if (e.code in (429, 500, 502, 503) or rate_limited) and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                last_err = f"HTTP {e.code}: {raw[:200]}"
                continue
            if parsed is not None:
                return parsed
            die(f"HTTP {e.code} @ {url}\n{raw[:500]}")
        except urllib.error.URLError as e:
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                last_err = str(e)
                continue
            die(f"网络错误 @ {url}: {e}")
    die(f"重试 {retries} 次后仍失败 @ {url}: {last_err}")


def check_code(payload, context=""):
    """Exit with a helpful message if the Feishu envelope signals an error."""
    code = payload.get("code", -1)
    if code == 0:
        return payload
    hint = ERROR_HINTS.get(code, "")
    msg = payload.get("msg") or payload.get("message") or ""
    die(f"飞书 API 错误 code={code} msg={msg} {('(' + context + ')') if context else ''}"
        + (f"\n  提示: {hint}" if hint else ""))


def request_tenant_token(app_id, app_secret):
    payload = http_json(
        "POST",
        f"{BASE_URL}/open-apis/auth/v3/tenant_access_token/internal",
        body={"app_id": app_id, "app_secret": app_secret},
    )
    check_code(payload, "获取 tenant_access_token")
    return {"token": payload["tenant_access_token"], "app_id": app_id, "base_url": BASE_URL,
            "expires_at": time.time() + payload.get("expire", 7200)}


def get_tenant_token(profile=None, *, refresh=False):
    """Cache only tokens issued for the selected app and API endpoint."""
    profile = profile or ACTIVE_PROFILE
    app_id, app_secret = load_credentials(profile)
    path = profile_dir(profile) / "token_cache.json"
    if not refresh:
        try:
            cache = json.loads(path.read_text(encoding="utf-8"))
            if (cache["app_id"] == app_id and cache["base_url"] == BASE_URL
                    and cache["expires_at"] - time.time() > 300):
                return cache["token"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    cache = request_tenant_token(app_id, app_secret)
    write_private_json(path, cache)
    return cache["token"]


def api_call(method, path, params=None, body=None, context="", *, profile=None):
    url = f"{BASE_URL}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    payload = http_json(method, url, headers={"Authorization": f"Bearer {get_tenant_token(profile)}"},
                        body=body, retries=3 if method.upper() == "GET" else 1)
    return check_code(payload, context or path)


def api_get(path, params=None, context=""):
    return api_call("GET", path, params=params, context=context)


# ---------------------------------------------------------------- URL parsing

URL_KIND_PATTERNS = [
    (r"/wiki/settings/([A-Za-z0-9]+)", "space"),  # token 是 space_id，不是 node_token
    (r"/wiki/([A-Za-z0-9]+)", "wiki"),
    (r"/docx/([A-Za-z0-9]+)", "docx"),
    (r"/docs/([A-Za-z0-9]+)", "doc"),
    (r"/sheets/([A-Za-z0-9]+)", "sheet"),
    (r"/base/([A-Za-z0-9]+)", "bitable"),
    (r"/file/([A-Za-z0-9]+)", "file"),
    (r"/drive/folder/([A-Za-z0-9]+)", "folder"),
    (r"/mindnotes?/([A-Za-z0-9]+)", "mindnote"),
    (r"/slides/([A-Za-z0-9]+)", "slides"),
]


def ref_host(ref):
    if ref and ref.strip().startswith(("http://", "https://")):
        return urllib.parse.urlsplit(ref.strip()).hostname
    return None


def select_profile(profile, ref):
    """Use an explicit profile or select one by the link's tenant domain."""
    host = ref_host(ref)
    tenant_host = host if host not in SHARED_HOSTS else None
    if profile is None and tenant_host not in (None, DEFAULT_HOST):
        matches = [
            path.parent.name
            for path in (CONFIG_DIR / "profiles").glob("*/credentials.json")
            if ref_host(read_profile(path.parent.name).get("wiki_url")) == tenant_host
        ]
        if len(matches) != 1:
            die(f"链接域名 {host} 无法匹配唯一的飞书配置。请先配置该租户，或指定 --profile。")
        profile = matches[0]

    profile = profile or "default"
    if profile == "default":
        profile_host, wiki_url = DEFAULT_HOST, None
    else:
        wiki_url = read_profile(profile).get("wiki_url")
        if not wiki_url:
            die(f"缺少 {profile} 的知识库配置。请在本机终端运行 feishu.py --profile {profile} configure")
        profile_host = ref_host(wiki_url)

    # Shared domains and bare tokens carry no tenant information.
    if tenant_host and profile_host not in SHARED_HOSTS and tenant_host != profile_host:
        die(f"链接域名 {host} 与 {profile} 配置的域名 {profile_host} 不符，请检查链接或 --profile。")
    if tenant_host == DEFAULT_HOST and profile != "default":
        die(f"链接域名 {host} 属于默认租户，请检查 --profile。")
    return profile, host or profile_host, wiki_url


def parse_ref(ref):
    """Return (kind, token, query_dict). Bare tokens are assumed wiki node tokens."""
    ref = ref.strip()
    if not ref.startswith("http"):
        return "wiki", ref, {}
    parsed = urllib.parse.urlparse(ref)
    query = dict(urllib.parse.parse_qsl(parsed.query))
    for pattern, kind in URL_KIND_PATTERNS:
        m = re.search(pattern, parsed.path)
        if m:
            return kind, m.group(1), query
    die(f"无法识别的飞书链接格式: {ref}\n支持: /wiki/ /docx/ /docs/ /sheets/ /base/ /file/ /drive/folder/")


def resolve_wiki_node(node_token):
    """wiki node_token -> node dict with obj_type/obj_token/space_id/title/has_child."""
    payload = api_get(
        "/open-apis/wiki/v2/spaces/get_node",
        {"token": node_token, "obj_type": "wiki"},
        "解析 wiki 节点（若报无权限：需把应用添加为该知识空间成员）",
    )
    return payload["data"]["node"]


def resolve_ref(ref):
    """Any supported ref -> dict(kind, obj_token, node: wiki-node-or-None, query)."""
    kind, token, query = parse_ref(ref)
    if kind == "wiki":
        node = resolve_wiki_node(token)
        return {"kind": node["obj_type"], "obj_token": node["obj_token"], "node": node, "query": query}
    return {"kind": kind, "obj_token": token, "node": None, "query": query}


def space_or_node(ref):
    """children/tree 入口：返回 (space_id, parent_node_token_or_None, title)。
    支持 /wiki/{node_token} 与 /wiki/settings/{space_id}（后者列顶层节点）。"""
    kind, token, _ = parse_ref(ref)
    if kind == "space":
        return token, None, f"(知识空间 {token} 顶层)"
    if kind != "wiki":
        die(f"children/tree 仅支持 wiki 链接，当前类型: {kind}")
    node = resolve_wiki_node(token)
    return node["space_id"], node["node_token"], node.get("title", "")


# ---------------------------------------------------------------- wiki listing

def list_children(space_id, parent_node_token=None):
    """parent_node_token=None 时列出知识空间的顶层（一级）节点。"""
    items, page_token = [], None
    while True:
        params = {"page_size": 50}
        if parent_node_token:
            params["parent_node_token"] = parent_node_token
        if page_token:
            params["page_token"] = page_token
        payload = api_get(f"/open-apis/wiki/v2/spaces/{space_id}/nodes", params, "列出子节点")
        data = payload.get("data", {})
        items.extend(data.get("items") or [])
        if not data.get("has_more"):
            return items
        page_token = data.get("page_token")


def cmd_children(args):
    space_id, parent_token, title = space_or_node(args.ref)
    items = list_children(space_id, parent_token)
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    print(f"# {title}  (space_id={space_id}, {len(items)} 个子节点)")
    for it in items:
        star = "+" if it.get("has_child") else "-"
        print(f"{star} [{it.get('obj_type')}] {it.get('title')}  "
              f"https://{args.host}/wiki/{it.get('node_token')}")


def cmd_tree(args):
    space_id, parent_token, title = space_or_node(args.ref)
    print(f"# {title}  (space_id={space_id})")

    def walk(parent, depth, prefix):
        if depth > args.depth:
            return
        for it in list_children(space_id, parent):
            print(f"{prefix}[{it.get('obj_type')}] {it.get('title')}  "
                  f"https://{args.host}/wiki/{it.get('node_token')}")
            if it.get("has_child"):
                walk(it["node_token"], depth + 1, prefix + "  ")

    walk(parent_token, 1, "")


def cmd_resolve(args):
    info = resolve_ref(args.ref)
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return
    print(f"kind={info['kind']}  obj_token={info['obj_token']}")
    if info["node"]:
        n = info["node"]
        print(f"title={n.get('title')}  space_id={n.get('space_id')}  "
              f"node_token={n.get('node_token')}  has_child={n.get('has_child')}")


# ---------------------------------------------------------------- content read

def read_docx_raw(document_id):
    payload = api_get(f"/open-apis/docx/v1/documents/{document_id}/raw_content",
                      {"lang": 0}, "读取 docx 纯文本")
    return payload["data"]["content"]


def read_doc_old(doc_token):
    payload = api_get(f"/open-apis/doc/v2/{doc_token}/raw_content", None, "读取旧版 doc")
    return payload["data"]["content"]


def list_docx_blocks(document_id):
    items, page_token = [], None
    while True:
        params = {"page_size": 500, "document_revision_id": -1}
        if page_token:
            params["page_token"] = page_token
        payload = api_get(f"/open-apis/docx/v1/documents/{document_id}/blocks",
                          params, "读取 docx blocks")
        data = payload.get("data", {})
        items.extend(data.get("items") or [])
        if not data.get("has_more"):
            return items
        page_token = data.get("page_token")


def block_text(block):
    """Extract visible text + hyperlink URLs from a docx block (best effort)."""
    texts = []
    for field in ("page", "text", "heading1", "heading2", "heading3", "heading4", "heading5",
                  "heading6", "heading7", "heading8", "heading9", "bullet", "ordered",
                  "code", "quote", "todo", "callout", "table_cell"):
        content = block.get(field)
        if not isinstance(content, dict):
            continue
        for el in content.get("elements", []):
            run = el.get("text_run")
            if run:
                t = run.get("content", "")
                link = (run.get("text_element_style") or {}).get("link", {}).get("url")
                if link:
                    t += f" <{urllib.parse.unquote(link)}>"
                texts.append(t)
            mention = el.get("mention_doc")
            if mention:
                texts.append(f"[{mention.get('title', '文档引用')}] <{urllib.parse.unquote(mention.get('url', ''))}>")
    return "".join(texts)


def cmd_blocks(args):
    info = resolve_ref(args.ref)
    if info["kind"] != "docx":
        die(f"blocks 仅支持新版 docx 文档，当前类型: {info['kind']}"
            + ("（旧版 doc 无 blocks API，用 read）" if info["kind"] == "doc" else ""))
    blocks = list_docx_blocks(info["obj_token"])
    if args.json:
        print(json.dumps(blocks, ensure_ascii=False, indent=2))
        return
    for b in blocks:
        t = block_text(b)
        if t.strip():
            print(f"[{b.get('block_type')}] {t}")


def read_sheet(spreadsheet_token, max_rows=300, max_cols=40):
    meta = api_get(f"/open-apis/sheets/v3/spreadsheets/{spreadsheet_token}/sheets/query",
                   None, "列出工作表")
    out = []
    for sh in meta["data"].get("sheets", []):
        sid, title = sh.get("sheet_id"), sh.get("title")
        grid = sh.get("grid_properties") or {}
        rows = min(grid.get("row_count", max_rows), max_rows)
        cols = min(grid.get("column_count", max_cols), max_cols)
        col_letter = ""
        n = cols
        while n > 0:
            n, r = divmod(n - 1, 26)
            col_letter = string.ascii_uppercase[r] + col_letter
        rng = f"{sid}!A1:{col_letter}{rows}"
        payload = api_get(
            f"/open-apis/sheets/v2/spreadsheets/{spreadsheet_token}/values/{rng}",
            {"valueRenderOption": "ToString"}, f"读取工作表 {title}")
        values = (payload["data"].get("valueRange") or {}).get("values") or []
        lines = [f"## sheet: {title} ({len(values)} 行, 上限 {max_rows} 行 x {max_cols} 列)"]
        for row in values:
            cells = ["" if c is None else str(c) for c in row]
            if any(c.strip() for c in cells):
                lines.append("\t".join(cells).rstrip())
        out.append("\n".join(lines))
    return "\n\n".join(out)


def list_bitable_tables(app_token):
    tables, page_token = [], None
    while True:
        params = {"page_size": 100}
        if page_token:
            params["page_token"] = page_token
        payload = api_get(f"/open-apis/bitable/v1/apps/{app_token}/tables", params, "列出数据表")
        data = payload.get("data", {})
        tables.extend(data.get("items") or [])
        if not data.get("has_more"):
            return tables
        page_token = data.get("page_token")


def read_bitable(app_token, table_hint=None, max_records=200):
    tables = list_bitable_tables(app_token)
    out = []
    for tb in tables:
        tid, name = tb.get("table_id"), tb.get("name")
        if table_hint and tid != table_hint:
            continue
        records, page_token = [], None
        while len(records) < max_records:
            params = {"page_size": min(100, max_records - len(records))}
            if page_token:
                params["page_token"] = page_token
            payload = api_call(
                "POST",
                f"/open-apis/bitable/v1/apps/{app_token}/tables/{tid}/records/search",
                params=params, body={}, context=f"读取记录 {name}")
            data = payload.get("data", {})
            records.extend(data.get("items") or [])
            if not data.get("has_more"):
                break
            page_token = data.get("page_token")
        records = records[:max_records]
        lines = [f"## table: {name} (取 {len(records)} 条记录, 上限 {max_records})"]
        for rec in records:
            fields = rec.get("fields", {})
            lines.append(json.dumps(fields, ensure_ascii=False))
        out.append("\n".join(lines))
    return "\n\n".join(out) if out else f"(bitable {app_token} 无数据表或 table 过滤无命中)"


def cmd_read(args):
    info = resolve_ref(args.ref)
    kind, obj = info["kind"], info["obj_token"]
    if kind == "space":
        die("这是知识空间设置链接（space_id），没有正文可读：用 children/tree 列其顶层节点")
    if info["node"]:
        print(f"=== {info['node'].get('title')} [{kind}] ===\n")
    if kind == "docx":
        print(read_docx_raw(obj))
    elif kind == "doc":
        print(read_doc_old(obj))
    elif kind == "sheet":
        print(read_sheet(obj, max_rows=args.max_rows))
    elif kind == "bitable":
        print(read_bitable(obj, table_hint=info["query"].get("table"),
                           max_records=args.max_records))
    elif kind in ("file", "folder", "mindnote", "slides"):
        die(f"类型 {kind} 不支持直接 read：file 用 download 命令；folder/mindnote/slides 暂未支持")
    else:
        die(f"未知对象类型: {kind}")
    if info["node"] and info["node"].get("has_child"):
        print("\n[提示] 该 wiki 节点还有子节点，可用 children/tree 命令列出。", file=sys.stderr)


def cmd_download(args):
    info = resolve_ref(args.ref)
    if info["kind"] != "file":
        die(f"download 仅支持 file 类型（drive 文件/附件），当前: {info['kind']}")
    url = f"{BASE_URL}/open-apis/drive/v1/files/{info['obj_token']}/download"
    req = urllib.request.Request(url)
    req.add_header("Authorization", f"Bearer {get_tenant_token()}")
    out = Path(args.out) if args.out else Path.cwd() / f"feishu_{info['obj_token']}"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            cd = resp.headers.get("Content-Disposition", "")
            m = re.search(r"filename\*?=(?:UTF-8''|\"?)([^\";]+)", cd)
            if m and not args.out:
                out = out.with_name(urllib.parse.unquote(m.group(1)))
            out.write_bytes(resp.read())
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            check_code(json.loads(raw), "下载文件")
        except json.JSONDecodeError:
            die(f"下载失败 HTTP {e.code}: {raw[:300]}")
    print(f"已下载 -> {out}")


def cmd_configure(args):
    profile = args.profile
    if not profile or profile == "default":
        die("请使用 --profile NAME configure 配置第二家组织，默认连接继续使用原凭据。")
    directory = profile_dir(profile)
    if not sys.stdin.isatty():
        die("请在本机终端运行 configure，App Secret 会以隐藏输入方式读取。")
    try:
        link = input("知识库设置页或入口文档链接: ").strip()
        host = ref_host(link)
        if not (link.startswith("https://") and host
                and (host == "feishu.cn" or host.endswith(".feishu.cn"))):
            die("请输入完整的 HTTPS 飞书知识库链接。")
        if host == DEFAULT_HOST:
            die("该链接属于默认租户，请复制新租户的知识库链接。")
        kind, token, _ = parse_ref(link)
        if kind not in ("space", "wiki"):
            die("请使用知识库设置页（/wiki/settings/…）或知识库页面（/wiki/…）的链接。")
        path = "wiki/settings" if kind == "space" else "wiki"
        wiki_url = f"https://{host}/{path}/{token}"
        app_id = input("App ID: ").strip()
        if not re.fullmatch(r"cli_[A-Za-z0-9]+", app_id):
            die("App ID 格式不正确，请从飞书开放平台的「凭证与基础信息」复制。")
        app_secret = getpass.getpass("App Secret（输入不显示）: ").strip()
        if not app_secret:
            die("App Secret 不能为空。")
    except (EOFError, KeyboardInterrupt):
        die("已取消配置。")

    cache = request_tenant_token(app_id, app_secret)
    write_private_json(directory / "credentials.json",
                       {"app_id": app_id, "app_secret": app_secret, "wiki_url": wiki_url})
    write_private_json(directory / "token_cache.json", cache)
    print(f"OK: {profile} 凭据有效，已保存。可运行 feishu.py --profile {profile} check 验证知识库。")


def cmd_check(args):
    get_tenant_token(refresh=args.refresh)
    print(f"OK: {ACTIVE_PROFILE} 的 tenant_access_token 获取成功，凭据有效。")
    if not args.ref:
        if args.edit:
            die("check --edit 需要一个具体文档链接。")
        return
    ref_kind, ref_token, _ = parse_ref(args.ref)
    if ref_kind == "space":
        if args.edit:
            die("check --edit 需要一个具体文档链接，可先用 tree 列出知识库页面。")
        space = api_get(f"/open-apis/wiki/v2/spaces/{ref_token}", context="读取知识空间信息")
        api_get(f"/open-apis/wiki/v2/spaces/{ref_token}/nodes", {"page_size": 1}, "读取知识空间顶层节点")
        name = space["data"]["space"].get("name") or ref_token
        print(f"OK: 可读取知识空间《{name}》及其目录。")
        return
    info = resolve_ref(args.ref)  # wiki 链接在此已实测 get_node 权限
    kind, obj = info["kind"], info["obj_token"]
    # 非 wiki 链接的 resolve 只是字符串解析，须再实测一次内容 API 才能断言可访问
    if kind == "docx":
        read_docx_raw(obj)
    elif kind == "doc":
        read_doc_old(obj)
    elif kind == "sheet":
        api_get(f"/open-apis/sheets/v3/spreadsheets/{obj}/sheets/query", None, "测试表格权限")
    elif kind == "bitable":
        list_bitable_tables(obj)
    elif not info["node"]:
        print(f"OK: 凭据有效（{kind} 类型未实测资源权限，实际访问时才验证）")
    if kind in ("docx", "doc", "sheet", "bitable") or info["node"]:
        print(f"OK: 可访问 {args.ref} -> kind={kind} obj_token={obj}")
    if args.edit:
        if kind not in ("docx", "doc", "sheet", "bitable", "file"):
            die(f"check --edit 不支持 {kind} 类型，请使用具体的云文档链接。")
        result = api_get(f"/open-apis/drive/v1/permissions/{obj}/members/auth",
                         {"type": kind, "action": "edit"}, "查询文档的编辑权限")
        if result.get("data", {}).get("auth_result") is not True:
            die("当前应用没有该文档的编辑权限，请检查知识库成员角色及单页权限。")
        print("OK: 飞书确认应用对该文档有编辑权限。")


def cmd_api(args):
    """JSON API entry point. Restrict to relative content API paths."""
    if not re.fullmatch(r"/open-apis/(?:wiki|docx|doc|docs|drive|sheets|bitable|board)/[A-Za-z0-9_./:-]+", args.path) or ".." in args.path:
        die("请提供 /open-apis/<资源>/... 相对路径；查询参数通过 --params-file 提供")
    def read_json(path):
        if path is None:
            return None
        try:
            value = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            die(f"无法读取 JSON 文件 {path}: {exc}")
        if not isinstance(value, dict):
            die("请求体和查询参数文件必须是 JSON 对象")
        return value
    body, params = read_json(args.body_file), read_json(args.params_file)
    if args.method == "GET" and body is not None:
        die("GET 请求请使用 --params-file，不传请求体")
    result = api_call(args.method, args.path, params=params, body=body)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    global ACTIVE_PROFILE
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--profile", help="飞书租户配置名，放在子命令前；可按已配置的链接域名自动选择")
    p.add_argument("--host", help="覆盖生成的子节点链接域名")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("configure", help="在本机终端配置命名租户，隐藏输入 App Secret")
    sp.set_defaults(func=cmd_configure)

    sp = sub.add_parser("check", help="验证凭据；可附带一个链接测试访问权限")
    sp.add_argument("ref", nargs="?", help="可选：一个飞书链接")
    sp.add_argument("--edit", action="store_true", help="查询单篇文档的编辑权限，不改动文档")
    sp.add_argument("--refresh", action="store_true", help="强制重新获取当前配置的令牌")
    sp.set_defaults(func=cmd_check)

    for name, func, help_ in [
        ("resolve", cmd_resolve, "解析链接 -> 对象类型/token"),
        ("children", cmd_children, "列出 wiki 节点的子节点"),
        ("blocks", cmd_blocks, "docx 结构化 blocks（含超链接）"),
    ]:
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("ref", nargs="?" if name == "children" else None,
                        help="飞书链接或 wiki node_token")
        sp.add_argument("--json", action="store_true", help="输出原始 JSON")
        sp.set_defaults(func=func)

    sp = sub.add_parser("read", help="读取文档内容（自动识别类型）")
    sp.add_argument("ref", help="飞书链接或 wiki node_token")
    sp.add_argument("--max-rows", type=int, default=300, help="sheet 每工作表最大行数（默认 300）")
    sp.add_argument("--max-records", type=int, default=200, help="bitable 每表最大记录数（默认 200）")
    sp.set_defaults(func=cmd_read)

    sp = sub.add_parser("tree", help="递归列出 wiki 子树")
    sp.add_argument("ref", nargs="?")
    sp.add_argument("--depth", type=int, default=2)
    sp.set_defaults(func=cmd_tree)

    sp = sub.add_parser("download", help="下载 drive 文件（pdf/pptx 等）")
    sp.add_argument("ref")
    sp.add_argument("--out", help="输出路径")
    sp.set_defaults(func=cmd_download)

    sp = sub.add_parser("api", help="通用 JSON API 读写；写请求不会自动重试")
    sp.add_argument("method", type=str.upper, choices=["GET", "POST", "PATCH", "PUT", "DELETE"])
    sp.add_argument("path", help="/open-apis/... 相对 API 路径")
    sp.add_argument("--body-file", help="JSON 请求体文件")
    sp.add_argument("--params-file", help="JSON 查询参数文件")
    sp.set_defaults(func=cmd_api)

    args = p.parse_args()
    if args.cmd != "configure":
        ACTIVE_PROFILE, host, wiki_url = select_profile(args.profile, getattr(args, "ref", None))
        args.host = args.host or host
        if args.cmd in ("check", "children", "tree") and not args.ref:
            args.ref = wiki_url
            if not args.ref and args.cmd != "check":
                p.error(f"{args.cmd} 需要链接或已配置知识库入口的 --profile")
    args.func(args)


if __name__ == "__main__":
    main()
