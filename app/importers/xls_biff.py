from __future__ import annotations

import struct
from pathlib import Path
from typing import Any


def _read_ole_stream(data: bytes, target_name: str = "Workbook") -> bytes:
    if data[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ValueError("Fayl haqiqiy OLE2 (.xls) formatida emas")

    sector_shift = struct.unpack_from("<H", data, 30)[0]
    mini_sector_shift = struct.unpack_from("<H", data, 32)[0]
    sector_size = 1 << sector_shift
    mini_sector_size = 1 << mini_sector_shift
    num_fat_sectors = struct.unpack_from("<I", data, 44)[0]
    first_dir_sector = struct.unpack_from("<I", data, 48)[0]
    mini_cutoff = struct.unpack_from("<I", data, 56)[0]
    first_minifat_sector = struct.unpack_from("<I", data, 60)[0]
    first_difat_sector = struct.unpack_from("<I", data, 68)[0]
    num_difat_sectors = struct.unpack_from("<I", data, 72)[0]

    def sec_offset(sec_id: int) -> int:
        return (sec_id + 1) * sector_size

    difat = list(struct.unpack_from("<109I", data, 76))
    difat_sec = first_difat_sector
    for _ in range(num_difat_sectors):
        if difat_sec >= 0xFFFFFFFC:
            break
        off = sec_offset(difat_sec)
        difat.extend(struct.unpack_from(f"<{sector_size // 4 - 1}I", data, off))
        difat_sec = struct.unpack_from("<I", data, off + sector_size - 4)[0]

    fat: list[int] = []
    for s in difat[:num_fat_sectors]:
        if s >= 0xFFFFFFFC:
            continue
        off = sec_offset(s)
        fat.extend(struct.unpack_from(f"<{sector_size // 4}I", data, off))

    def read_chain(start_sec: int) -> bytes:
        out = bytearray()
        s = start_sec
        seen: set[int] = set()
        while s < 0xFFFFFFFA and s not in seen:
            seen.add(s)
            off = sec_offset(s)
            out.extend(data[off : off + sector_size])
            s = fat[s]
        return bytes(out)

    dir_bytes = read_chain(first_dir_sector)
    entries: list[tuple[str, int, int, int]] = []
    for i in range(0, len(dir_bytes), 128):
        entry = dir_bytes[i : i + 128]
        if len(entry) < 128:
            break
        name_len = struct.unpack_from("<H", entry, 64)[0]
        if name_len == 0:
            continue
        name = entry[: max(0, name_len - 2)].decode("utf-16-le", errors="replace")
        etype = entry[66]
        start_sec = struct.unpack_from("<I", entry, 116)[0]
        size = struct.unpack_from("<Q", entry, 120)[0] & 0xFFFFFFFF
        entries.append((name, etype, start_sec, size))

    for name, etype, start_sec, size in entries:
        if name.lower() == target_name.lower() or (
            target_name == "Workbook" and name.lower() in ("workbook", "book")
        ):
            if size >= mini_cutoff or etype == 5:
                return read_chain(start_sec)[:size]
            root_start = entries[0][2]
            root_size = entries[0][3]
            mini_stream = read_chain(root_start)[:root_size]
            minifat_bytes = read_chain(first_minifat_sector)
            minifat = struct.unpack_from(f"<{len(minifat_bytes) // 4}I", minifat_bytes, 0)
            out = bytearray()
            s = start_sec
            seen: set[int] = set()
            while s < 0xFFFFFFFA and s not in seen:
                seen.add(s)
                off = s * mini_sector_size
                out.extend(mini_stream[off : off + mini_sector_size])
                s = minifat[s]
            return bytes(out)[:size]
    raise KeyError(f"'{target_name}' oqimi topilmadi")


def _parse_biff_records(stream: bytes) -> list[tuple[int, bytes]]:
    pos = 0
    records: list[tuple[int, bytes]] = []
    while pos + 4 <= len(stream):
        rec_id, rec_len = struct.unpack_from("<HH", stream, pos)
        pos += 4
        rec_data = stream[pos : pos + rec_len]
        pos += rec_len
        records.append((rec_id, rec_data))
    return records


def _decode_rk(rk_val: int) -> int | float:
    is_div100 = rk_val & 1
    is_int = rk_val & 2
    if is_int:
        val: int | float = struct.unpack("<i", struct.pack("<I", rk_val & 0xFFFFFFFC))[0] >> 2
    else:
        raw = struct.pack("<Q", (rk_val & 0xFFFFFFFC) << 32)
        val = struct.unpack("<d", raw)[0]
    if is_div100:
        val = val / 100.0
    if isinstance(val, float) and val.is_integer():
        return int(val)
    return val


def _read_sst(records: list[tuple[int, bytes]], start_idx: int) -> list[str]:
    _, first_data = records[start_idx]
    chunks = [first_data]
    j = start_idx + 1
    while j < len(records) and records[j][0] == 0x003C:  # CONTINUE
        chunks.append(records[j][1])
        j += 1

    chunk_idx = 0
    offset = 8
    total_unique = struct.unpack_from("<I", chunks[0], 4)[0]

    def read_u8() -> int:
        nonlocal chunk_idx, offset
        if offset >= len(chunks[chunk_idx]):
            chunk_idx += 1
            offset = 0
        b = chunks[chunk_idx][offset]
        offset += 1
        return b

    def read_u16() -> int:
        return read_u8() | (read_u8() << 8)

    def read_u32() -> int:
        return read_u8() | (read_u8() << 8) | (read_u8() << 16) | (read_u8() << 24)

    def read_chars(cch: int, is_utf16: bool) -> str:
        nonlocal chunk_idx, offset
        parts: list[str] = []
        rem = cch
        while rem > 0:
            if offset >= len(chunks[chunk_idx]):
                chunk_idx += 1
                offset = 0
                flag = chunks[chunk_idx][offset]
                offset += 1
                is_utf16 = bool(flag & 1)
            avail = len(chunks[chunk_idx]) - offset
            if is_utf16:
                take = min(rem, avail // 2)
                raw = chunks[chunk_idx][offset : offset + take * 2]
                parts.append(raw.decode("utf-16-le", errors="replace"))
                offset += take * 2
                rem -= take
            else:
                take = min(rem, avail)
                raw = chunks[chunk_idx][offset : offset + take]
                parts.append(raw.decode("latin1", errors="replace"))
                offset += take
                rem -= take
        return "".join(parts)

    strings: list[str] = []
    for _ in range(total_unique):
        if chunk_idx >= len(chunks):
            break
        cch = read_u16()
        flags = read_u8()
        is_utf16 = bool(flags & 0x01)
        has_ext = bool(flags & 0x04)
        has_rich = bool(flags & 0x08)
        rt_count = read_u16() if has_rich else 0
        ext_size = read_u32() if has_ext else 0
        strings.append(read_chars(cch, is_utf16))
        for _ in range(rt_count * 4 + ext_size):
            read_u8()
    return strings


def read_xls_sheets(file_path: Path) -> dict[str, list[list[Any]]]:
    """Read a binary BIFF8 .xls workbook into {sheet_name: [row_values, ...]}."""
    data = file_path.read_bytes()
    wb_stream = _read_ole_stream(data)
    records = _parse_biff_records(wb_stream)

    sst: list[str] = []
    sheet_names: list[str] = []
    for idx, (rid, rdata) in enumerate(records):
        if rid == 0x0085:  # BOUNDSHEET
            cch = rdata[6]
            flags = rdata[7]
            if flags & 1:
                sname = rdata[8 : 8 + cch * 2].decode("utf-16-le", errors="replace")
            else:
                sname = rdata[8 : 8 + cch].decode("latin1", errors="replace")
            sheet_names.append(sname)
        elif rid == 0x00FC:  # SST
            sst = _read_sst(records, idx)

    result: dict[str, list[list[Any]]] = {}
    sheet_idx = -1
    cells: dict[tuple[int, int], Any] = {}
    in_globals = True

    for rid, rdata in records:
        if rid == 0x0809:  # BOF
            biff_type = struct.unpack_from("<H", rdata, 2)[0]
            if biff_type == 0x0005:
                in_globals = True
            elif biff_type == 0x0010:
                in_globals = False
                sheet_idx += 1
                cells = {}
        elif rid == 0x000A:  # EOF
            if not in_globals and 0 <= sheet_idx < len(sheet_names):
                sname = sheet_names[sheet_idx]
                if cells:
                    max_r = max(r for r, _ in cells)
                    max_c = max(c for _, c in cells)
                    rows: list[list[Any]] = []
                    for r in range(max_r + 1):
                        row = [cells.get((r, c)) for c in range(max_c + 1)]
                        if any(v is not None for v in row):
                            rows.append(row)
                    result[sname] = rows
                else:
                    result[sname] = []
                in_globals = True
        elif not in_globals:
            if rid == 0x00FD:  # LABELSST
                r, c, _, sst_idx = struct.unpack_from("<HHHI", rdata, 0)
                cells[(r, c)] = sst[sst_idx] if sst_idx < len(sst) else None
            elif rid == 0x0204:  # LABEL
                r, c, _, cch = struct.unpack_from("<HHHH", rdata, 0)
                flags = rdata[8]
                if flags & 1:
                    val = rdata[9 : 9 + cch * 2].decode("utf-16-le", errors="replace")
                else:
                    val = rdata[9 : 9 + cch].decode("latin1", errors="replace")
                cells[(r, c)] = val
            elif rid == 0x0203:  # NUMBER
                r, c, _ = struct.unpack_from("<HHH", rdata, 0)
                val = struct.unpack_from("<d", rdata, 6)[0]
                if val.is_integer():
                    val = int(val)
                cells[(r, c)] = val
            elif rid == 0x027E:  # RK
                r, c, _ = struct.unpack_from("<HHH", rdata, 0)
                rk_val = struct.unpack_from("<I", rdata, 6)[0]
                cells[(r, c)] = _decode_rk(rk_val)
            elif rid == 0x00BD:  # MULRK
                r, c_first = struct.unpack_from("<HH", rdata, 0)
                c_last = struct.unpack_from("<H", rdata, len(rdata) - 2)[0]
                pos = 4
                for c in range(c_first, c_last + 1):
                    _, rk_val = struct.unpack_from("<HI", rdata, pos)
                    cells[(r, c)] = _decode_rk(rk_val)
                    pos += 6
            elif rid == 0x0006:  # FORMULA
                r, c, _ = struct.unpack_from("<HHH", rdata, 0)
                res_bytes = rdata[6:14]
                if res_bytes[6:8] != b"\xff\xff":
                    val = struct.unpack_from("<d", res_bytes, 0)[0]
                    if val.is_integer():
                        val = int(val)
                    cells[(r, c)] = val
    return result
