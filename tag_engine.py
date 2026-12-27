import ast, hashlib, json, os, re, subprocess, sys

SHARED_DIR = "/tmp/bodhi_workspace"
DISSECTOR_DIR = "/tmp/bodhi_dissector"
TARGET_REPO = os.environ.get("TARGET_REPO", "retina")
GH_TOKEN = os.environ.get("GH_PAT") or ""

os.makedirs(SHARED_DIR, exist_ok=True)
print(f"🏷️ [TAG ENGINE v2.1] Bắt đầu dán nhãn kết hợp KHUÔN MẪU và KINH NGHIỆM cho {TARGET_REPO}...")

storage_dir = f"{SHARED_DIR}/storage"
if not os.path.exists(storage_dir):
    storage_url = (
        f"https://x-access-token:{GH_TOKEN}@github.com/100048777766367/storage.git"
        if GH_TOKEN
        else "https://github.com/100048777766367/storage.git"
    )
    res = subprocess.run(["git", "clone", "--depth", "1", storage_url, storage_dir], capture_output=True, text=True)
    if res.returncode != 0:
        print(f"🔴 Lỗi không thể kéo Storage: {res.stderr}")
        sys.exit(1)


def _sync_from_dissector() -> bool:
    """Bridges open-dir/open-file/open-code outputs (/tmp/bodhi_dissector/*_out.json) into /tmp/bodhi_workspace/*_data.json."""
    mapping = [
        (f"{DISSECTOR_DIR}/dir_out.json", f"{SHARED_DIR}/dir_data.json", "directories"),
        (f"{DISSECTOR_DIR}/file_out.json", f"{SHARED_DIR}/file_data.json", "files"),
        (f"{DISSECTOR_DIR}/code_out.json", f"{SHARED_DIR}/code_data.json", None),
    ]
    if not all(os.path.exists(src) for src, _, _ in mapping):
        return False

    print(f"🔗 [TAG ENGINE] Phát hiện dữ liệu từ Đội Giải Phẫu ({DISSECTOR_DIR}/*_out.json), tự động đồng bộ...")
    for src, dst, wrap_key in mapping:
        with open(src, "r", encoding="utf-8") as fr:
            payload = json.load(fr)
        if wrap_key and isinstance(payload, list):
            payload = {wrap_key: payload}
        elif wrap_key and isinstance(payload, dict) and wrap_key not in payload:
            payload = {wrap_key: payload.get("items", [])}
        with open(dst, "w", encoding="utf-8") as fw:
            json.dump(payload, fw, indent=2, ensure_ascii=False)
    return True


def ensure_raw_data(target_repo: str) -> None:
    required = [f"{SHARED_DIR}/dir_data.json", f"{SHARED_DIR}/file_data.json", f"{SHARED_DIR}/code_data.json"]
    if all(os.path.exists(p) for p in required):
        return
    if _sync_from_dissector():
        return

    print(f"ℹ️ [TAG ENGINE] Không thấy dữ liệu quét sẵn trong {SHARED_DIR} hoặc {DISSECTOR_DIR}, tự động quét {target_repo}...")
    target_src = f"{SHARED_DIR}/target_src_{target_repo}"
    scan_root = target_src
    if not os.path.exists(target_src):
        target_url = (
            f"https://x-access-token:{GH_TOKEN}@github.com/100048777766367/{target_repo}.git"
            if GH_TOKEN
            else f"https://github.com/100048777766367/{target_repo}.git"
        )
        clone_res = subprocess.run(["git", "clone", "--depth", "1", target_url, target_src], capture_output=True, text=True)
        if clone_res.returncode != 0:
            print(f"⚠️ Không thể kéo repo đích {target_repo}, chuyển sang quét thư mục hiện tại: {clone_res.stderr.strip()}")
            scan_root = "."

    directories = []
    files = []
    classes = []
    functions = []

    for root, dirnames, filenames in os.walk(scan_root):
        dirnames[:] = [d for d in dirnames if d not in {".git", "__pycache__", "node_modules", ".venv"}]
        rel_dir = os.path.relpath(root, scan_root).replace("\\", "/")
        depth = 0 if rel_dir == "." else rel_dir.count("/") + 1
        directories.append({"path": rel_dir, "depth": depth, "file_count": len(filenames)})

        for fname in filenames:
            full_path = os.path.join(root, fname)
            rel_path = os.path.relpath(full_path, scan_root).replace("\\", "/")
            try:
                with open(full_path, "rb") as fb:
                    raw = fb.read()
            except OSError:
                continue
            files.append({
                "path": rel_path,
                "hash": hashlib.sha256(raw).hexdigest(),
                "size": len(raw),
            })
            if fname.endswith(".py"):
                try:
                    src_text = raw.decode("utf-8", errors="ignore")
                    tree = ast.parse(src_text)
                    for node in ast.walk(tree):
                        if isinstance(node, ast.ClassDef):
                            classes.append({"name": node.name, "file": rel_path, "line": node.lineno})
                        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            snippet = ast.get_source_segment(src_text, node) or ""
                            functions.append({
                                "name": node.name,
                                "file": rel_path,
                                "line": node.lineno,
                                "snippet": snippet[:500],
                            })
                except SyntaxError:
                    pass

    with open(f"{SHARED_DIR}/dir_data.json", "w", encoding="utf-8") as f:
        json.dump({"directories": directories}, f, indent=2, ensure_ascii=False)
    with open(f"{SHARED_DIR}/file_data.json", "w", encoding="utf-8") as f:
        json.dump({"files": files}, f, indent=2, ensure_ascii=False)
    with open(f"{SHARED_DIR}/code_data.json", "w", encoding="utf-8") as f:
        json.dump({"classes": classes, "functions": functions}, f, indent=2, ensure_ascii=False)


ensure_raw_data(TARGET_REPO)

try:
    with open(f"{storage_dir}/file_registry.json", "r", encoding="utf-8") as f: file_reg = json.load(f)
    with open(f"{storage_dir}/dir_registry.json", "r", encoding="utf-8") as f: dir_reg = json.load(f)

    with open(f"{SHARED_DIR}/dir_data.json", "r", encoding="utf-8") as f: d_data = json.load(f)["directories"]
    with open(f"{SHARED_DIR}/file_data.json", "r", encoding="utf-8") as f: f_data = json.load(f)["files"]
    with open(f"{SHARED_DIR}/code_data.json", "r", encoding="utf-8") as f: c_data = json.load(f)
except Exception as e:
    print(f"🔴 Lỗi đọc dữ liệu thô: {e}")
    sys.exit(1)

normalized = re.sub(r'[_\.\s]+', '-', re.sub(r'([a-z])([A-Z])', r'\1-\2', TARGET_REPO)).lower().split('-')
r_root = normalized[0]
r_branch = normalized[1] if len(normalized) > 1 and not normalized[1].startswith(("g","v")) else "core"
r_gen = 0
for tok in normalized:
    m = re.match(r'^(?:g|gen|v)(\d+)$', tok)
    if m: r_gen = int(m.group(1))

canonical_repo_id = f"{r_root}-{r_branch}-g{r_gen}-00"

micro_passports = {
    "provenance_header": {
        "tags": ["#CHỨNG_CHỈ_XUẤT_XỨ", "#PROVENANCE_IDENTITY"],
        "repo_name": TARGET_REPO,
        "canonical_id": canonical_repo_id,
        "root_ancestor": r_root,
        "branch": r_branch,
        "generation": f"g{r_gen}"
    },
    "tier_2_directories": [], "tier_3_files": [], "tier_4_classes": [], "tier_5_functions": []
}

for d in d_data:
    base_dir = os.path.basename(d["path"]).lower()
    role = dir_reg.get(base_dir, "📂 THƯ MỤC TÙY BIẾN / KINH NGHIỆM ĐỘNG")
    d_clean = d["path"].replace("/", "_").replace("\\", "_")
    micro_passports["tier_2_directories"].append({
        "canonical_id": f"dir-{TARGET_REPO}-{d_clean}-g{r_gen}",
        "path": d["path"], "depth": d["depth"], "file_count": d["file_count"], "role_label": role
    })

blueprint_tags = file_reg.get("blueprint_tags", {})
for f in f_data:
    fp = f["path"]
    ext = os.path.splitext(fp)[1].lower()
    if not ext and "dockerfile" in fp.lower(): ext = "dockerfile"

    lang_label = file_reg.get("extensions", {}).get(ext, "📄 File Không Đuôi")
    is_core_template = False
    file_tags = []
    role_desc = "Thành phần mã nguồn động"

    for core_file, c_tags in blueprint_tags.items():
        if fp == core_file or fp.endswith("/" + core_file):
            file_tags = list(c_tags)
            role_desc = "Trụ cột khuôn mẫu (Khóa cứng)"
            is_core_template = True
            break

    if not is_core_template:
        for kw, role_str in file_reg.get("role_rules", {}).items():
            if kw in fp.lower():
                role_desc = role_str
                break
        file_tags.append("#TỆP_SÁNG_TẠO_TÙY_BIẾN")
        if ext in [".json", ".yaml"]: file_tags.append("#DỮ_LIỆU_TRỌNG_SỐ")
        if ext in [".py", ".c", ".cpp", ".java", ".go", ".rs"]: file_tags.append("#MÃ_THỰC_THI_ĐỘNG")

    f_clean = fp.replace("/", "_").replace("\\", "_").replace(".", "_")
    micro_passports["tier_3_files"].append({
        "canonical_id": f"file-{TARGET_REPO}-{f_clean}-g{r_gen}",
        "path": fp, "hash": f["hash"], "size_bytes": f["size"],
        "language_tag": lang_label, "role_tag": role_desc, "biological_tags": file_tags
    })

for cls in c_data.get("classes", []):
    f_clean = os.path.splitext(os.path.basename(cls["file"]))[0]
    micro_passports["tier_4_classes"].append({
        "canonical_id": f"class-{TARGET_REPO}-{f_clean}-{cls['name']}",
        "class_name": cls["name"], "file": cls["file"], "line_start": cls["line"]
    })

for fn in c_data.get("functions", []):
    f_clean = os.path.splitext(os.path.basename(fn["file"]))[0]
    snip = fn.get("snippet", "").lower()

    tags = []
    if "assert" in snip or "try" in snip or "require" in snip: tags.append("#GUARDED_LÁ_CHẮN")
    if "^" in snip or "xor" in snip: tags.append("#XOR_MẦM_ĐỘT_BIẾN")
    if "request" in snip or "socket" in snip or "fetch" in snip: tags.append("#THỤ_CẢM_RECEPTOR")
    if "print" in snip or "write" in snip or "emit" in snip: tags.append("#TÁC_TỬ_ACTUATOR")
    if not tags: tags.append("#NORMAL_THỰC_THI")

    micro_passports["tier_5_functions"].append({
        "canonical_id": f"fn-{TARGET_REPO}-{f_clean}-{fn['name']}",
        "func_name": fn["name"], "file": fn["file"], "line_start": fn["line"],
        "biological_tags": tags
    })

os.makedirs(f"{storage_dir}/micro_passports", exist_ok=True)
output_path = f"{storage_dir}/micro_passports/{TARGET_REPO}_passports.json"

with open(output_path, "w", encoding="utf-8") as fw:
    json.dump(micro_passports, fw, indent=4, ensure_ascii=False)

os.chdir(storage_dir)
status_res = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True)
if not status_res.stdout.strip():
    print(f"👑 [TAG ENGINE] Căn cước vi mô cho {TARGET_REPO} đã đồng bộ (không có thay đổi mới).")
elif not GH_TOKEN:
    print(f"👑 [TAG ENGINE] Đã tạo căn cước vi mô cục bộ cho {TARGET_REPO} (bỏ qua push vì chưa cấu hình GH_PAT).")
else:
    subprocess.run(["git", "config", "--global", "user.name", "Bodhi-Tag-Bot"])
    subprocess.run(["git", "config", "--global", "user.email", "tag@bodhi.node"])
    subprocess.run(["git", "add", "-A"])
    subprocess.run(["git", "commit", "-m", f"🏷️ [Dynamic Tagging] Lưu căn cước vi mô (Mẫu + Kinh nghiệm) cho {TARGET_REPO} [skip ci]"])
    push_res = subprocess.run(["git", "push", "origin", "main"], capture_output=True, text=True)

    if push_res.returncode == 0:
        print(f"👑 [TAG ENGINE] Đã dán nhãn kết hợp KHUÔN MẪU và KINH NGHIỆM thành công!")
    else:
        print(f"⚠️ Lỗi đẩy Git từ Trạm Tag: {push_res.stderr.strip()}")
