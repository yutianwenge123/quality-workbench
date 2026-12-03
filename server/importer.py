"""数据接入：把工厂里真实存在的 CSV / Excel 检测台账转成标准检测事件。

工厂的现实是「每家园区的表格长得都不一样」，所以这里做三件事：
1. 认得常见表头写法（中文/英文/缩写），自动给出字段映射建议；
2. 逐行校验并给出**行号级**错误，而不是一句「格式不正确」；
3. 导入前先出一份体检报告（多少行、多少件、哪些行不能进），确认后再入库。

只依赖标准库：CSV/TSV 直接解析，XLSX 用 zipfile + XML 解析，不需要 pandas。
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import zipfile
from datetime import date, datetime, timedelta

REQUIRED = ("unit_id", "product_id", "operation_id", "equipment_id", "batch_id", "event_date", "result")
OPTIONAL = ("attempt", "defect_code", "shift")
MAX_ROWS = 100000
PREVIEW_ROWS = 12
MAX_ISSUES = 200

# 表头别名：同一含义的不同写法。匹配时忽略大小写、空格、下划线、括号内容。
ALIASES: dict[str, tuple[str, ...]] = {
    "unit_id": ("unit_id", "unitid", "单件", "单件编号", "单元", "单元编号", "产品序列号", "序列号", "条码",
                "qr码", "二维码", "sn", "serialno", "serial", "工件编号", "件号"),
    "product_id": ("product_id", "productid", "product", "产品", "产品编号", "产品代码", "产品型号", "型号",
                   "机型", "料号", "物料编码", "sku", "item"),
    "operation_id": ("operation_id", "operationid", "operation", "工序", "工序编号", "工序名称", "工序代码",
                     "工站", "站点", "制程", "process", "op"),
    "equipment_id": ("equipment_id", "equipmentid", "equipment", "设备", "设备编号", "设备名称", "机台", "机台号",
                     "机床", "机器", "machine", "device"),
    "batch_id": ("batch_id", "batchid", "batch", "批次", "批次号", "批号", "lot", "lotno", "生产批号"),
    "event_date": ("event_date", "eventdate", "日期", "检测日期", "生产日期", "检验日期", "时间", "date",
                   "day", "recorddate"),
    "attempt": ("attempt", "检测次数", "检验次数", "次数", "轮次", "重检次数", "retry", "try"),
    "result": ("result", "结果", "判定", "检测结果", "检验结果", "结论", "是否合格", "status", "judge"),
    "defect_code": ("defect_code", "defectcode", "defect", "缺陷", "缺陷类型", "缺陷代码", "不良", "不良类型",
                    "不良现象", "不良代码", "不良项", "ng项", "故障类型"),
    "shift": ("shift", "班次", "班组", "班别", "shiftname"),
}

PASS_VALUES = {"pass", "ok", "y", "yes", "true", "1", "合格", "通过", "良品", "良", "p", "正常", "o"}
FAIL_VALUES = {"fail", "ng", "n", "no", "false", "0", "不合格", "不通过", "不良", "报废", "f", "异常", "x", "次品"}

DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d", "%d/%m/%Y", "%m/%d/%Y",
                "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y%m%d%H%M%S")

FIELD_LABELS = {"unit_id": "单件编号", "product_id": "产品", "operation_id": "工序", "equipment_id": "设备",
                "batch_id": "批次", "event_date": "检测日期", "attempt": "检测次数", "result": "检测结果",
                "defect_code": "缺陷类型", "shift": "班次"}


class ImportError_(ValueError):
    """导入阶段的用户可读错误。"""


def _canon(name: str) -> str:
    text = str(name or "").strip().lower()
    text = re.sub(r"[（(].*?[)）]", "", text)       # 去掉「（必填）」这类括注
    return re.sub(r"[\s_\-/\\:：]+", "", text)


def suggest_mapping(headers: list[str]) -> dict[str, str]:
    """按别名表猜测字段映射；同一列不会被两个字段抢占。"""
    canon = {header: _canon(header) for header in headers}
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for field, aliases in ALIASES.items():
        for header, key in canon.items():
            if header in used or not key:
                continue
            if key in aliases:
                mapping[field] = header
                used.add(header)
                break
        if field in mapping:
            continue
        # 退一步做包含匹配（例如「产品序列号(SN)」→ unit_id）
        for header, key in canon.items():
            if header in used or not key:
                continue
            if any(len(alias) >= 2 and alias in key for alias in aliases):
                mapping[field] = header
                used.add(header)
                break
    return mapping


# ---------------------------------------------------------------- 解析
def _decode(data: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "gbk", "big5"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8(替换非法字符)"


def _parse_delimited(text: str, filename: str) -> tuple[list[str], list[list[str]], str]:
    sample = text[:4096]
    if filename.lower().endswith(".tsv"):
        delimiter = "\t"
    else:
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
        except csv.Error:
            delimiter = ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [row for row in reader if any(str(cell).strip() for cell in row)]
    if not rows:
        raise ImportError_("文件是空的，没有解析到任何行")
    headers = [str(cell).strip() for cell in rows[0]]
    return headers, rows[1:], delimiter


def _xlsx_cells(xml: str, shared: list[str]) -> list[list[str]]:
    """极简 XLSX 单元格解析：只取文本与数值，够用且不引入第三方依赖。"""
    rows: list[list[str]] = []
    for row_xml in re.findall(r"<row\b[^>]*>(.*?)</row>", xml, re.DOTALL):
        cells: dict[int, str] = {}
        for attrs, body in re.findall(r"<c\b([^>]*)>(.*?)</c>", row_xml, re.DOTALL):
            ref = re.search(r'r="([A-Z]+)\d+"', attrs)
            if not ref:
                continue
            index = 0
            for char in ref.group(1):
                index = index * 26 + (ord(char) - 64)
            index -= 1
            kind = re.search(r't="([^"]+)"', attrs)
            value = ""
            if kind and kind.group(1) == "s":
                hit = re.search(r"<v>(\d+)</v>", body)
                if hit and int(hit.group(1)) < len(shared):
                    value = shared[int(hit.group(1))]
            elif kind and kind.group(1) == "inlineStr":
                value = "".join(re.findall(r"<t[^>]*>(.*?)</t>", body, re.DOTALL))
            else:
                hit = re.search(r"<v>(.*?)</v>", body, re.DOTALL)
                value = hit.group(1) if hit else ""
            cells[index] = _unescape(value)
        if cells:
            width = max(cells) + 1
            rows.append([cells.get(i, "") for i in range(width)])
    return rows


def _unescape(text: str) -> str:
    return (text.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
                .replace("&apos;", "'").replace("&amp;", "&"))


def _parse_xlsx(data: bytes) -> tuple[list[str], list[list[str]], str]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as error:
        raise ImportError_("这个文件不是有效的 Excel（.xlsx）文件") from error
    names = archive.namelist()
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
        shared = [_unescape("".join(re.findall(r"<t[^>]*>(.*?)</t>", item, re.DOTALL)))
                  for item in re.findall(r"<si>(.*?)</si>", archive.read("xl/sharedStrings.xml").decode("utf-8"), re.DOTALL)]
    sheet = next((n for n in names if re.match(r"xl/worksheets/sheet1\.xml$", n)), None) \
        or next((n for n in names if n.startswith("xl/worksheets/sheet")), None)
    if not sheet:
        raise ImportError_("Excel 里没有找到工作表")
    rows = _xlsx_cells(archive.read(sheet).decode("utf-8"), shared)
    if not rows:
        raise ImportError_("Excel 首个工作表是空的")
    headers = [str(cell).strip() for cell in rows[0]]
    return headers, [r for r in rows[1:] if any(str(c).strip() for c in r)], "xlsx"


def parse_upload(data: bytes, filename: str) -> dict:
    if len(data) > 40 * 1024 * 1024:
        raise ImportError_("文件超过 40MB，请拆分后再导入")
    if filename.lower().endswith((".xlsx", ".xlsm")):
        headers, rows, delimiter = _parse_xlsx(data)
        encoding = "xlsx"
    elif filename.lower().endswith(".xls"):
        raise ImportError_("不支持旧版 .xls，请在 Excel 里另存为 .xlsx 或 CSV 后再导入")
    else:
        text, encoding = _decode(data)
        headers, rows, delimiter = _parse_delimited(text, filename)
    if not headers:
        raise ImportError_("没有识别到表头")
    if len(rows) > MAX_ROWS:
        raise ImportError_(f"单次最多导入 {MAX_ROWS} 行，当前 {len(rows)} 行，请拆分文件")
    return {"headers": headers, "rows": rows, "delimiter": delimiter, "encoding": encoding}


# ---------------------------------------------------------------- 归一化
def _norm_date(value: str) -> str | None:
    text = str(value).strip()
    if not text:
        return None
    # Excel 日期序列号（1900 起算）
    if re.fullmatch(r"\d{5}(\.\d+)?", text):
        serial = int(float(text))
        if 20000 <= serial <= 80000:
            return (date(1899, 12, 30) + timedelta(days=serial)).isoformat()
    text = text.replace("年", "-").replace("月", "-").replace("日", "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text).date().isoformat()
    except ValueError:
        return None


def _norm_result(value: str) -> str | None:
    key = str(value).strip().lower()
    if key in PASS_VALUES:
        return "PASS"
    if key in FAIL_VALUES:
        return "FAIL"
    for token, mapped in (("合格", "PASS"), ("通过", "PASS"), ("pass", "PASS"),
                          ("不合格", "FAIL"), ("不通过", "FAIL"), ("fail", "FAIL"), ("ng", "FAIL")):
        if token in key and not (mapped == "PASS" and "不合格" in key):
            return mapped
    return None


def normalize(parsed: dict, mapping: dict[str, str]) -> dict:
    headers: list[str] = parsed["headers"]
    rows: list[list[str]] = parsed["rows"]
    index = {header: position for position, header in enumerate(headers)}
    missing = [field for field in REQUIRED if not mapping.get(field)]
    if missing:
        return {"ok": False, "missing_required": missing,
                "message": "缺少必填列：" + "、".join(FIELD_LABELS[f] for f in missing)
                           + "。请在下方把源文件的列指给对应字段。",
                "headers": headers, "mapping": mapping, "issues": [], "preview": [],
                "stats": {"rows": len(rows), "valid": 0, "invalid": 0}}

    def cell(row: list[str], field: str) -> str:
        header = mapping.get(field)
        if not header:
            return ""
        position = index.get(header)
        if position is None or position >= len(row):
            return ""
        return str(row[position]).strip()

    records, issues, seen = [], [], set()
    first_units: set[tuple[str, str]] = set()
    date_min = date_max = None
    invalid = 0
    for offset, row in enumerate(rows, start=2):  # 表头占第 1 行
        values = {field: cell(row, field) for field in REQUIRED + OPTIONAL}
        row_errors: list[str] = []
        for field in REQUIRED:
            if not values[field]:
                row_errors.append(f"{FIELD_LABELS[field]}为空")
        event_date = _norm_date(values["event_date"]) if values["event_date"] else None
        if values["event_date"] and not event_date:
            row_errors.append(f"日期「{values['event_date']}」无法识别")
        result = _norm_result(values["result"]) if values["result"] else None
        if values["result"] and not result:
            row_errors.append(f"结果「{values['result']}」无法识别（应为合格/不合格、PASS/FAIL、OK/NG）")
        attempt_text = values.get("attempt") or "1"
        try:
            attempt = int(float(attempt_text))
            if attempt < 1:
                raise ValueError
        except ValueError:
            attempt = 1
            row_errors.append(f"检测次数「{attempt_text}」不是正整数，已按 1 处理")
        if row_errors and any("为空" in message or "无法识别" in message for message in row_errors):
            invalid += 1
            if len(issues) < MAX_ISSUES:
                issues.append({"row": offset, "level": "error",
                               "message": "；".join(row_errors), "unit_id": values["unit_id"],
                               "product_id": values["product_id"]})
            continue
        key = (values["unit_id"], values["operation_id"], attempt)
        if key in seen:
            invalid += 1
            if len(issues) < MAX_ISSUES:
                issues.append({"row": offset, "level": "error",
                               "message": f"同一单件「{values['unit_id']}」在工序「{values['operation_id']}」的第 {attempt} 次检测重复",
                               "unit_id": values["unit_id"], "product_id": values["product_id"]})
            continue
        seen.add(key)
        if attempt == 1:
            first_units.add(key[:2])
        record = {"unit_id": values["unit_id"], "product_id": values["product_id"],
                  "operation_id": values["operation_id"], "equipment_id": values["equipment_id"],
                  "batch_id": values["batch_id"], "event_date": event_date, "attempt": attempt,
                  "result": result, "defect_code": values.get("defect_code") or "",
                  "shift": values.get("shift") or ""}
        records.append(record)
        date_min = event_date if date_min is None or event_date < date_min else date_min
        date_max = event_date if date_max is None or event_date > date_max else date_max

    orphans = [r for r in records if r["attempt"] > 1 and (r["unit_id"], r["operation_id"]) not in first_units]
    if orphans:
        invalid += len(orphans)
        if len(issues) < MAX_ISSUES:
            issues.append({"row": 0, "level": "error",
                           "message": f"有 {len(orphans)} 条复测记录找不到对应的首次检测（例如单件 {orphans[0]['unit_id']}），"
                                      "复测必须与首次记录一起导入",
                           "unit_id": orphans[0]["unit_id"], "product_id": orphans[0]["product_id"]})
        orphan_keys = {(r["unit_id"], r["operation_id"], r["attempt"]) for r in orphans}
        records = [r for r in records if (r["unit_id"], r["operation_id"], r["attempt"]) not in orphan_keys]

    defects = sorted({r["defect_code"] for r in records if r["defect_code"]})
    shifts = sorted({r["shift"] for r in records if r["shift"]})
    return {
        "ok": bool(records) and not missing,
        "missing_required": [],
        "message": ("可以导入" if records else "没有可导入的有效行"),
        "headers": headers, "mapping": mapping,
        "issues": issues,
        "issue_summary": {"error": invalid, "truncated": invalid > MAX_ISSUES},
        "preview": records[:PREVIEW_ROWS],
        "stats": {"rows": len(rows), "valid": len(records), "invalid": invalid,
                  "first_attempts": sum(1 for r in records if r["attempt"] == 1),
                  "retests": sum(1 for r in records if r["attempt"] > 1),
                  "products": sorted({r["product_id"] for r in records}),
                  "operations": sorted({r["operation_id"] for r in records}),
                  "equipment": sorted({r["equipment_id"] for r in records}),
                  "defects": defects, "shifts": shifts,
                  "date_min": date_min, "date_max": date_max},
        "records": records,
    }


def fingerprint(records: list[dict], source_key: str) -> str:
    payload = source_key + "|" + "|".join(
        f"{r['unit_id']}~{r['operation_id']}~{r['attempt']}~{r['result']}"
        for r in sorted(records, key=lambda r: (r["unit_id"], r["operation_id"], r["attempt"])))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
