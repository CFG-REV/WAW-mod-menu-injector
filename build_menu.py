#!/usr/bin/env python3
"""
build_menu.py - puts a mod menu into a World at War save, or pulls one out of a save.

Files it uses (all in this folder):
    build_menu.py        this script
    clean_savegame.svg   a brand new save from the campaign map "mak", exported from Horizon as the whole
                         package (the file starts with CON). Every new menu is built on a copy of it.
    mod_menu.cfg         your menu: one dvar per line, written as  name value
                         Lines starting with // or # are notes and are skipped.
    extract.svg          optional: a modded save you want to pull a menu out of

How to use it:
    Double-click it (or run: python build_menu.py) and pick an option.
    1  Inject   Reads mod_menu.cfg and writes it into a copy of clean_savegame.svg, saved as
                modded_savegame.svg. mod_menu.cfg is never changed.
                Then open modded_savegame.svg in Horizon, click Rehash and Resign, and copy it to USB.
    2  Extract  Reads extract.svg and writes the menu inside it to extracted_menu.cfg, one dvar per line.
    You can skip the question with:  python build_menu.py inject [menu.cfg]   or   python build_menu.py extract [file.svg]

Button icons:
    Write {BTN_A} {BTN_B} {BTN_X} {BTN_Y} {BTN_LB} {BTN_RB} {BTN_LT} {BTN_RT} {BTN_UP} {BTN_DOWN} {BTN_BACK}
    anywhere in a value and it becomes that button's icon in game. {CHR_n} gives icon number n (1 to 31).

Size limit:
    Keep menus at or below 79 chunks (the builder warns above this); the number of dvars that fit
    depends on their names and values. Larger menus have crashed while loading ("failed allocating
    49 bytes"). Dvar names must all be different, ignoring case (Menu and menu are the same name).
"""
import os, re, sys, struct, hashlib

# =====================================================================================================
# HOW THE MENU GETS INTO THE SAVE
# =====================================================================================================
#
# THE SAVE FILE (.svg)
# --------------------
# An Xbox 360 save is a "package": a container with one file inside it, a bit like a zip file.
#
#   The package
#     - It starts with a header: the save's name, details, and the Xbox signature.
#     - After the header, the save is cut into pieces called blocks, each 4 KB long.
#
#   Why the Xbox can tell if a save has been changed
#     - For every block, the package also stores a "check code" (a hash). It is a short code worked
#       out from the block's contents.
#     - When the Xbox loads a save, it works out the check code for each block again and compares it
#       with the stored one. If any of them don't match, the Xbox says the save is damaged.
#     - The check codes are kept in their own blocks, and those blocks have check codes too, and so
#       on up to the header. So if we change one block, we have to update its check code, then the
#       check code of the block holding that, and so on up to the header.
#     - The script does all of that for you. The only part it can't do is the Xbox signature in the
#       header, which is why you click Rehash and Resign in Horizon afterwards.
#
#   The file inside (the actual game save)
#     - Most of it is the game's own data: the map, your position, your weapons and so on. The script
#       never touches any of that.
#     - Part of it is a list of saved dvars (game settings). When the save loads, the game creates
#       every dvar in that list with its saved value. That list is where the menu lives. Every line
#       of mod_menu.cfg becomes one dvar in it.
#     - 'activeaction'. The game runs its value as commands as soon as the save
#       loads. That is what starts the menu up (binds the BACK button and so on).
#
# HOW THE DVAR LIST IS STORED
# ---------------------------
#   Each dvar is written as four parts, one after another:
#   [length of the name][the name][length of the value][the value, ending with a return character]
#   The lengths are 4-byte numbers. All the dvars are joined end to end.
#
#   The list ends with FF FF FF FF. Then it is cut into chunks. The byte in front of each chunk is its
#   length in 8-byte units: 7F = 127 x 8 = 1016 bytes, so a full chunk takes 1017 bytes.
#   This is what "chunks" means in the size limit: a menu of 79 chunks takes up 79 x 1017 bytes.
#
#   A save made by the game ends the list with a shorter chunk (for example 78 = 960 bytes), and keeps
#   8 more bytes after the FF FF FF FF. The script keeps those 8 bytes, writes only full 7F chunks and
#   fills the rest of the last chunk with FF bytes (the same as every working menu save).
#
#   The list starts straight after the bytes 89 7F. Two numbers elsewhere in the file record how big
#   things are, and they have to grow or shrink with the list:
#     - one sits 52 bytes before the list (it points to the section after the list)
#     - one sits at byte 1104 of the file
#   The script checks that both point where they should before and after the change.
#
# WHAT OPTION 1 (INJECT) DOES, STEP BY STEP
# -----------------------------------------
#   1. Reads mod_menu.cfg. Skips blank lines and notes, turns {BTN_X} and the rest into button icons,
#      and stops with an error if two dvars share a name.
#   2. Opens clean_savegame.svg, follows the package's block layout, and copies out the file inside.
#   3. Finds the old dvar list in that file (it searches for 89 7F followed by valid chunks, and there
#      must be exactly one match).
#   4. Writes every dvar from your cfg in the format above, cuts it into chunks, and puts the new
#      chunks where the old ones were. Everything after the list just moves along.
#   5. Adds the change in size to the two size numbers.
#   6. Reads the new list back and compares it to your cfg, checks both size numbers 
#      and checks that every byte before and after the list is exactly the same as before.
#   7. Builds a new package around the new file by copying the header from clean_savegame.svg, writes the
#      file into the blocks, works out a new fingerprint for every block, then for every hash block,
#      and finally puts the new top fingerprints in the header.
#   8. Reads the new package back, re-checks every fingerprint, and only then saves modded_savegame.svg.
#
#   The script can't make the Xbox signature itself, which is why you still click Rehash and Resign in
#   Horizon before copying the save to USB.
#
# OPTION 2 (EXTRACT)
# ------------------
#   Does steps 2 and 3 on extract.svg, then reads each dvar out of the chunks and writes it to
#   extracted_menu.cfg as name value. Button icon characters are written back as {BTN_X} and so on.
# =====================================================================================================
def sha1(b): return hashlib.sha1(b).digest()
def u24le(b): return b[0]|(b[1]<<8)|(b[2]<<16)
TBL=2  # hash tables occupy 2 blocks in these packages (primary + backup)
class Pkg:
    def __init__(s,path=None,data=None):
        s.d=bytearray(open(path,'rb').read() if data is None else data)
        d=s.d
        s.first=((struct.unpack('>I',d[0x340:0x344])[0]+0xFFF)&0xF000)
        s.total=struct.unpack('>I',d[0x379+0x1C:0x379+0x20])[0]
    def data_pos(s,n):
        l0=n//0xAA+1; l1=(n//0x70E4+1) if n>=0xAA else 0
        return s.first+(n+(l0+l1)*TBL)*0x1000
    def l0_pos(s,k):
        return s.first+(0 if k==0 else k*(0xAA+TBL)+TBL)*0x1000
    def l1_pos(s): return s.first+(0xAA+TBL)*0x1000
    def block(s,n): p=s.data_pos(n); return bytes(s.d[p:p+0x1000])
    def file_entry(s):
        e=s.block(0)[:0x40]
        return dict(start=u24le(e[0x2F:0x32]),size=struct.unpack('>I',e[0x34:0x38])[0])
    def inner(s):
        f=s.file_entry(); out=b''.join(s.block(f['start']+i) for i in range(-(-f['size']//0x1000)))
        return out[:f['size']]
    def verify(s):
        n_total=s.total; ok=True; msgs=[]
        nk=-(-n_total//0xAA)
        for k in range(nk):
            tp=s.l0_pos(k); tbl=bytes(s.d[tp:tp+0x1000])
            if tbl!=bytes(s.d[tp+0x1000:tp+0x2000]): msgs.append('L0 %d copies differ'%k)
            for j in range(min(0xAA,n_total-k*0xAA)):
                n=k*0xAA+j
                if sha1(s.block(n))!=tbl[j*24:j*24+20]: ok=False; msgs.append('data hash bad block %d'%n); break
        if n_total>0xAA:
            lp=s.l1_pos(); l1=bytes(s.d[lp:lp+0x1000])
            for k in range(nk):
                tp=s.l0_pos(k)
                if sha1(bytes(s.d[tp:tp+0x1000]))!=l1[k*24:k*24+20]: ok=False; msgs.append('L1 entry %d bad'%k)
            top=l1
        else:
            tp=s.l0_pos(0); top=bytes(s.d[tp:tp+0x1000])
        if sha1(top)!=bytes(s.d[0x381:0x395]): ok=False; msgs.append('top hash bad')
        if sha1(bytes(s.d[0x344:s.first]))!=bytes(s.d[0x32c:0x340]): ok=False; msgs.append('header hash bad')
        return ok,msgs


def build_pkg(template_path, inner):
    T=Pkg(template_path); first=T.first
    n_file=-(-len(inner)//0x1000); total=1+n_file
    assert total>0xAA, 'builder is for >170-block packages'
    nk=-(-total//0xAA)
    out=bytearray(T.data_pos(total-1)+0x1000)
    out[:first]=T.d[:first]
    ft=bytearray(T.block(0))   # block 0: file table (template's, with updated entry)
    ft[0x29:0x2C]=n_file.to_bytes(3,'little'); ft[0x2C:0x2F]=n_file.to_bytes(3,'little')
    ft[0x2F:0x32]=(1).to_bytes(3,'little'); ft[0x34:0x38]=len(inner).to_bytes(4,'big')
    blocks=[bytes(ft)]
    padded=inner+b'\x00'*(n_file*0x1000-len(inner))
    blocks+=[padded[i*0x1000:(i+1)*0x1000] for i in range(n_file)]
    for n,b in enumerate(blocks):
        p=T.data_pos(n); out[p:p+0x1000]=b
    l0=[]
    for k in range(nk):   # L0 hash tables
        tbl=bytearray(0x1000)
        for j in range(min(0xAA,total-k*0xAA)):
            n=k*0xAA+j
            nxt=0xFFFFFF if (n==0 or n==total-1) else n+1
            tbl[j*24:j*24+20]=sha1(blocks[n]); tbl[j*24+20]=0x80; tbl[j*24+21:j*24+24]=nxt.to_bytes(3,'big')
        l0.append(bytes(tbl)); p=T.l0_pos(k); out[p:p+0x1000]=tbl; out[p+0x1000:p+0x2000]=tbl
    l1=bytearray(0x1000)   # L1 hash table
    for k in range(nk):
        l1[k*24:k*24+20]=sha1(l0[k]); l1[k*24+20]=0x80; l1[k*24+21:k*24+24]=k.to_bytes(3,'big')
    tp=T.l1_pos(); l1[0xFF0:0xFF4]=bytes(T.d[tp+0xFF0:tp+0xFF4])   # keep template's stale count (287 in every >170 package seen)
    out[tp:tp+0x1000]=l1; out[tp+0x1000:tp+0x2000]=l1
    for k in range(min(nk,0xAA)):   # the template's backup L1 copy has different flag bytes; mirror them
        out[tp+0x1000+k*24+20]=T.d[tp+0x1000+k*24+20]
    out[0x381:0x395]=sha1(bytes(l1))   # volume descriptor + header hash
    out[0x395:0x399]=total.to_bytes(4,'big'); out[0x399:0x39D]=(0).to_bytes(4,'big')
    out[0x32C:0x340]=sha1(bytes(out[0x344:first]))
    return bytes(out)


CHUNK = 1016
F2_OFFSET = 1104
F1_END = bytes.fromhex('8301000c0000ffff0000')   # what the size number before the list points to
NAME_RE = re.compile(rb'[A-Za-z_0-9]+')


def parse_pairs(d, i=0):
    out = []
    while i + 8 <= len(d):
        n = int.from_bytes(d[i:i+4], 'big')
        if not (0 < n < 64): break
        name = d[i+4:i+4+n]
        if not NAME_RE.fullmatch(name): break
        j = i + 4 + n
        V = int.from_bytes(d[j:j+4], 'big')
        if V > 4000 or j + 4 + V > len(d): break
        out.append((name, d[j+4:j+4+V])); i = j + 4 + V
    return out, i


def read_runs(d, p):
    """Read the chunk run starting at p. The byte before each chunk is its length in 8-byte units:
    7F = 127 x 8 = 1016 bytes (a full chunk). Saves written by the game end the dvar list with a shorter
    chunk (e.g. 78 = 960 bytes); the run stops at the first byte that is not a length (0 or 80+).
    Returns (joined data, number of chunks, bytes the run takes up in the file)."""
    parts = []; start = p
    while p < len(d) and 0 < d[p] < 0x80:
        size = d[p] * 8
        parts.append(d[p+1:p+1+size]); p += 1 + size
        if size != CHUNK: break        # a short chunk is always the last one
    return b''.join(parts), len(parts), p - start


def dechunk(d, p):
    data, n, _ = read_runs(d, p)
    return data, n


def chunk(stream, tail=b''):
    """dvar stream + FFFFFFFF end mark + tail (bytes the game keeps after the end mark), padded with FF
    into full 1016-byte chunks"""
    body = stream + b'\xff\xff\xff\xff' + tail
    n = -(-len(body) // CHUNK)
    padded = body + b'\xff' * (n * CHUNK - len(body))
    return b''.join(b'\x7f' + padded[i*CHUNK:(i+1)*CHUNK] for i in range(n)), n


def find_block(d):
    """-> (marker, chunks, pairs, span, tail)"""
    cands = []
    for m in re.finditer(b'\x89\x7f', d):
        marker = m.start() + 1
        data, n, span = read_runs(d, marker)
        pairs, end = parse_pairs(data)
        if pairs and data[end:end+4] == b'\xff\xff\xff\xff':
            tail = data[end+4:].rstrip(b'\xff')   # game-made saves keep 8 bytes here; old menu saves only FF padding
            cands.append((marker, n, pairs, span, tail))
    if len(cands) != 1:
        raise SystemExit(f'could not uniquely locate the dvar block ({len(cands)} candidates)')
    return cands[0]


GLYPHS = {'A': 1, 'B': 2, 'X': 3, 'Y': 4, 'LB': 5, 'RB': 6, 'LT': 18, 'RT': 19, 'UP': 20, 'DOWN': 21, 'BACK': 15}   # Xbox button-icon characters
def glyphs(text):
    """{BTN_X} -> the game's X-button icon character; {CHR_23} -> character number 23 (any icon code)."""
    text = re.sub(r'\{BTN_(\w+)\}', lambda m: chr(GLYPHS[m.group(1).upper()]) if m.group(1).upper() in GLYPHS else m.group(0), text)
    return re.sub(r'\{CHR_(\d+)\}', lambda m: chr(int(m.group(1))) if 1 <= int(m.group(1)) < 32 else m.group(0), text)


def parse_cfg(text):
    entries = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith(('//', '#')): continue   # blank lines and notes
        name, _, value = line.partition(' ')
        if not NAME_RE.fullmatch(name.encode()): raise SystemExit(f'mod_menu.cfg line {n}: bad dvar name {name!r}')
        if not value.strip(): raise SystemExit(f'mod_menu.cfg line {n}: {name} has no value')
        entries.append((name, glyphs(value)))
    low = [n.lower() for n, _ in entries]
    dup = {n for n in low if low.count(n) > 1}
    if dup: raise SystemExit(f'duplicate dvar names (names ignore upper/lower case): {sorted(dup)}')
    return entries


def encode(entries):
    blob = b''
    for name, value in entries:
        nb = name.encode('latin-1'); vb = value.encode('latin-1') + b'\r'
        if len(vb) - 1 > 900:
            print(f'  WARNING: {name} is {len(vb)-1} bytes; working saves go up to ~820, 900 is untested')
        blob += len(nb).to_bytes(4, 'big') + nb + len(vb).to_bytes(4, 'big') + vb
    return blob


def be32(d, o): return int.from_bytes(d[o:o+4], 'big')


def sizes_ok(d, marker):
    """Both size numbers must point where they do in every save checked (old menu saves and game-made ones):
    F1 (52 bytes before the list) to the start of a '83 01 00 0C 00 00 FF FF 00 00' section, and
    F2 (byte 1104) to a copy of the number stored at byte 1108."""
    f1 = marker - 52
    e1 = f1 + 4 + be32(d, f1)
    e2 = F2_OFFSET + 8 + be32(d, F2_OFFSET)
    return d[e1:e1+10] == F1_END and e2 + 4 <= len(d) and be32(d, e2) == be32(d, F2_OFFSET + 4)


def make_inner(base, entries):
    marker, _, _, span_old, tail = find_block(base)
    if not sizes_ok(base, marker):
        raise SystemExit('the size numbers in clean_savegame.svg do not look as expected - is it a "mak" campaign save?')
    new_chunks, n_new = chunk(encode(entries), tail)
    delta = len(new_chunks) - span_old
    out = bytearray(base[:marker] + new_chunks + base[marker + span_old:])
    out[F2_OFFSET:F2_OFFSET+4] = (be32(base, F2_OFFSET) + delta).to_bytes(4, 'big')
    out[marker-52:marker-48] = (be32(base, marker-52) + delta).to_bytes(4, 'big')
    return bytes(out), (marker, span_old, n_new, delta, tail)


def check(base, new, entries, info):
    marker, span_old, n_new, delta, tail = info
    m2, n2, pairs2, span_new, tail2 = find_block(new)
    got = {p[0].decode(): p[1] for p in pairs2}
    assert n2 == n_new and m2 == marker and span_new == n_new * (CHUNK + 1) and tail2 == tail
    assert len(pairs2) == len(entries) and all(got[n] == v.encode('latin-1') + b'\r' for n, v in entries)
    assert be32(new, marker - 52) - be32(base, marker - 52) == delta and sizes_ok(new, marker)
    assert be32(new, F2_OFFSET) - be32(base, F2_OFFSET) == delta
    end_new = marker + span_new; end_old = marker + span_old
    assert new[end_new:] == base[end_old:] and new[end_new:end_new+8] == bytes.fromhex('81010000000003ff')
    keep = bytearray(new)   # everything except the two size fields and the chunk run is untouched
    for o in (F2_OFFSET, marker - 52): keep[o:o+4] = base[o:o+4]
    assert bytes(keep[:marker]) == base[:marker]


def read_text(path):
    raw = open(path, 'rb').read()
    if raw.startswith(b'\xef\xbb\xbf'): raw = raw[3:]          # strip a UTF-8 BOM if Notepad added one
    return raw.decode('latin-1')


MAX_CHUNKS = 79   # menus up to 77 chunks (kov) work; past 79 they crashed (574 dvars/85 and 579/86 did)


def space_report(used, count, tail_len=8):
    """bytes used by the menu and how much is left before MAX_CHUNKS; each dvar costs 9 + name + value bytes.
    tail_len: bytes the game keeps after the end mark (8 in clean_savegame.svg, which every menu is built on)"""
    room = MAX_CHUNKS * CHUNK - 4 - tail_len           # minus the FFFFFFFF end mark and the game's tail bytes
    left = room - used
    avg = used / count if count else 0
    print('space: %d of %d bytes used (%d chunks max), %d bytes left' % (used, room, MAX_CHUNKS, left))
    if left >= 0:
        print('       about %d more dvars at this menu average of %d bytes each' % (left // avg if avg else 0, avg))
    else:
        print('WARNING: %d bytes over the %d-chunk limit - saves this big crashed in game' % (-left, MAX_CHUNKS))


def run(cfg_name='mod_menu.cfg'):
    folder = os.path.dirname(os.path.abspath(__file__))
    cfg_path = os.path.join(folder, cfg_name)
    base_path = os.path.join(folder, 'clean_savegame.svg')
    out_path = os.path.join(folder, 'modded_savegame.svg')
    if not os.path.isfile(base_path):
        raise SystemExit('Could not find clean_savegame.svg in ' + folder)
    if not os.path.isfile(cfg_path): raise SystemExit('Could not find %s in %s' % (cfg_name, folder))
    print('menu :', cfg_name)
    entries = parse_cfg(read_text(cfg_path))
    try:
        base = Pkg(base_path).inner()
    except Exception as e:
        raise SystemExit('clean_savegame.svg is not a readable save package (%s)' % e)
    new, info = make_inner(base, entries)
    check(base, new, entries, info)
    pkg = build_pkg(base_path, new)
    ok, msgs = Pkg(data=pkg).verify()
    if not ok or Pkg(data=pkg).inner() != new:
        raise SystemExit('internal check failed: %s' % msgs)
    open(out_path, 'wb').write(pkg)
    n_new = info[2]
    print('%d dvars -> %d chunks, all package hashes verified' % (len(entries), n_new))
    space_report(len(encode(entries)), len(entries), len(info[4]))
    print('wrote:', out_path)
    print('Next: open it in Horizon, Rehash + Resign, copy to your USB drive.')



# =====================================================================================================
# EXTRACTOR  (option 2: modded save -> extracted_menu.cfg)
# Uses the same package reader (Pkg) and dvar-block parser as the builder, but searches more loosely so it
# also reads other people's saves: any [7F][1016 bytes] chunk run whose joined data parses as
# [len][name][len][value]... ending in FFFFFFFF; if several match, the one with the most dvars wins.
# =====================================================================================================
def find_block_any(d):
    best = None
    for m in re.finditer(b'\x7f', d):
        p = m.start()
        if not (0 < int.from_bytes(d[p+1:p+5], 'big') < 64): continue
        data, n = dechunk(d, p)
        pairs, end = parse_pairs(data)
        if len(pairs) >= 3 and data[end:end+4] == b'\xff\xff\xff\xff':
            if best is None or len(pairs) > len(best[2]): best = (p, n, pairs)
    return best


GLYPH_NAMES = {v: k for k, v in GLYPHS.items()}
def tokens(text):
    """button-icon control characters -> readable {BTN_X} / {CHR_23} tokens (the builder turns them back)"""
    return re.sub(r'[\x01-\x08\x0b\x0c\x0e-\x1f]', lambda m: '{BTN_%s}' % GLYPH_NAMES[ord(m.group())]
                  if ord(m.group()) in GLYPH_NAMES else '{CHR_%d}' % ord(m.group()), text)


def extract(path):
    b = find_block_any(Pkg(path).inner())
    if not b: return None
    marker, n, pairs = b
    out = []; used = 0
    for name, val in pairs:
        v = val[:-1] if val.endswith(b'\r') else val
        out.append((name.decode('latin-1'), tokens(v.decode('latin-1'))))
        used += 9 + len(name) + len(v)                  # same count as encode(): bytes it takes when injected
    return out, n, used


def run_extract(src=None):
    folder = os.path.dirname(os.path.abspath(__file__))
    if not src:
        src = os.path.join(folder, 'extract.svg')
        if not os.path.exists(src):
            raise SystemExit('Put the modded save in this folder and name it  extract.svg  (or run: python build_menu.py extract <file.svg>)')
    dst = os.path.join(folder, 'extracted_menu.cfg')
    try:
        res = extract(src)
    except (OSError, AssertionError, struct.error, IndexError, ValueError) as e:
        raise SystemExit(f'{src}: could not read it as a save package ({e})')
    if not res: raise SystemExit(f'{os.path.basename(src)}: no mod menu (saved dvar block) found - is this a clean or non-mak save?')
    pairs, n, used = res
    with open(dst, 'w', encoding='latin-1', newline='\n') as f:
        f.write('\n'.join(f'{k} {v}' for k, v in pairs) + '\n')
    print(f'{os.path.basename(src)}: {len(pairs)} dvars in {n} chunks -> {dst}')
    print('if injected into clean_savegame.svg:')
    space_report(used, len(pairs))


def main():
    args = sys.argv[1:]
    a = args[0].lower() if args else ''
    if a in ('inject', 'build', '1'): return run(*args[1:2])   # optional menu file name, e.g. "kov menu.cfg"
    if a in ('extract', '2'): return run_extract(args[1] if len(args) > 1 else None)
    print('Mod menu tool')
    print('  1 = Inject mod_menu.cfg  (mod_menu.cfg -> modded_savegame.svg, cfg is not changed)')
    print('  2 = Extract menu         (extract.svg -> extracted_menu.cfg)')
    while True:
        try: c = input('Choose 1 or 2: ').strip()
        except EOFError: return
        if c == '1': return run()
        if c == '2': return run_extract()
        print('Type 1 or 2.')


if __name__ == '__main__':
    try:
        main()
    except SystemExit as e:
        if e.code not in (None, 0): print('\nERROR:', e.code)
    except Exception as e:
        print('\nERROR: %s: %s' % (type(e).__name__, e))
    if sys.stdin and sys.stdin.isatty():
        try: input('\nPress Enter to close...')
        except EOFError: pass
