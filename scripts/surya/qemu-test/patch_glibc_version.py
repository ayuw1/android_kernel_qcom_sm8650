import struct, sys, os

def elf_hash(name: bytes) -> int:
    h = 0
    for c in name:
        h = (h << 4) + c
        h &= 0xFFFFFFFF
        g = h & 0xF0000000
        if g:
            h ^= g >> 24
        h &= (~g) & 0xFFFFFFFF
    return h

def parse_sh(path):
    d = bytearray(open(path,'rb').read())
    assert d[:4] == b'\x7fELF' and d[4] == 2  # 64-bit
    e_shoff, = struct.unpack_from('<Q', d, 40)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from('<HHH', d, 0x3A)
    secs = []
    for i in range(e_shnum):
        off = e_shoff + i*e_shentsize
        name, typ, flags, addr, offset, size, link = struct.unpack_from('<IIQQQQI', d, off)
        secs.append((name, typ, offset, size, link))
    shstr_off = secs[e_shstrndx][2]
    def sec_name(n):
        end = d.index(b'\0', shstr_off+n)
        return d[shstr_off+n:end].decode()
    return d, {sec_name(s[0]): s for s in secs}

def dynstr_get(d, secs, secname, off):
    s = secs[secname]
    start = s[2] + off
    end = d.index(b'\0', start)
    return d[start:end].decode()

def patch_file(path):
    if not os.path.isfile(path):
        return 0
    try:
        d, secs = parse_sh(path)
    except Exception:
        return 0
    if '.gnu.version_r' not in secs or '.dynstr' not in secs:
        return 0
    vs = secs['.gnu.version_r']
    dyn = secs['.dynstr']
    patched = 0
    off = vs[2]; endoff = vs[2]+vs[3]
    while off < endoff:
        vn_version, vn_cnt, vn_file, vn_aux, vn_next = struct.unpack_from('<HHIII', d, off)
        aoff = off + vn_aux
        for _ in range(vn_cnt):
            vna_hash, vna_flags, vna_other, vna_name, vna_next = struct.unpack_from('<IHHII', d, aoff)
            nm = dynstr_get(d, secs, '.dynstr', vna_name)
            if nm == 'GLIBC_2.38':
                struct.pack_into('<I', d, aoff, elf_hash(b'GLIBC_2.36'))
                patched += 1
            if vna_next == 0: break
            aoff += vna_next
        if vn_next == 0: break
        off += vn_next
    if patched:
        # replace the version name strings in .dynstr (same length)
        s_off, s_size = dyn[2], dyn[3]
        seg = bytes(d[s_off:s_off+s_size]).replace(b'GLIBC_2.38', b'GLIBC_2.36')
        d[s_off:s_off+s_size] = seg
        open(path,'wb').write(d)
    return patched

# sanity-check elf_hash against a system binary's GLIBC_2.36 verneed
d, secs = parse_sh('/bin/ls')
vs = secs['.gnu.version_r']
off = vs[2]; found = None
while True:
    vn_version, vn_cnt, vn_file, vn_aux, vn_next = struct.unpack_from('<HHIII', d, off)
    aoff = off + vn_aux
    for _ in range(vn_cnt):
        vna_hash, vna_flags, vna_other, vna_name, vna_next = struct.unpack_from('<IHHII', d, aoff)
        if dynstr_get(d, secs, '.dynstr', vna_name) == 'GLIBC_2.36':
            found = vna_hash
        if vna_next == 0: break
        aoff += vna_next
    if vn_next == 0: break
    off += vn_next
mine = elf_hash(b'GLIBC_2.36')
print(f'elf_hash sanity: mine={mine:#x} ls={found if found is None else hex(found)} match={mine==found}')

base = sys.argv[1]
total = 0
for root, dirs, files in os.walk(base):
    for f in files:
        p = os.path.join(root, f)
        n = patch_file(p)
        if n: print('patched', p, n); total += n
print('total verneed entries patched:', total)
