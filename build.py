#!/usr/bin/env python3
"""Накладывает iOS-патч на оригинальный SmartTube beta APK и собирает APK (без подписи)."""
import argparse, os, shutil, subprocess, sys, zipfile, struct, zlib, re, json, glob

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = None
OLD_PKG = 'org.smarttube.beta'

def run(cmd, **kw):
    print('+', ' '.join(cmd), flush=True)
    r = subprocess.run(cmd, **kw)
    if r.returncode: sys.exit(f'FAILED: {cmd[0]} (код {r.returncode})')
    return r

def apktool(*a):
    run(['java', '-jar', ARGS.apktool, *a])

def copy_tree(src, dst):
    for d, _, fs in os.walk(src):
        for f in fs:
            s = os.path.join(d, f)
            t = os.path.join(dst, os.path.relpath(s, src))
            os.makedirs(os.path.dirname(t), exist_ok=True)
            shutil.copy(s, t)

def apply_patch(tree, patchfile):
    if os.path.getsize(patchfile) == 0: return
    r = subprocess.run(['patch', '-p1', '-F3', '--no-backup-if-mismatch', '-d', tree, '-i', os.path.abspath(patchfile)],
                       capture_output=True, text=True)
    print(r.stdout)
    if r.returncode:
        print(r.stderr)
        sys.exit('ПАТЧ НЕ ЛОЖИТСЯ на эту версию — нужно обновить патч вручную (см. вывод выше).')

def check_dex(data, name):
    ok = len(data) > 112 and data[:4] == b'dex\n' and struct.unpack('<I', data[32:36])[0] == len(data) \
         and struct.unpack('<I', data[8:12])[0] == zlib.adler32(data[12:]) & 0xffffffff
    if not ok: sys.exit(f'Битый {name}')

def main():
    work = ARGS.work
    shutil.rmtree(work, ignore_errors=True); os.makedirs(work)
    global PATCH
    zipfile.ZipFile(os.path.join(HERE, 'patch.zip')).extractall(work)
    PATCH = os.path.join(work, 'patch')
    res, sm = os.path.join(work, 'res'), os.path.join(work, 'smali')

    apktool('d', '-s', '-f', ARGS.apk, '-o', res)
    apktool('d', '-r', '-f', ARGS.apk, '-o', sm)

    # --- патч ресурсов
    apply_patch(res, os.path.join(PATCH, 'res.patch'))
    # --- патч smali
    apply_patch(sm, os.path.join(PATCH, 'smali.patch'))
    # --- новые/бинарные файлы
    for sub, tree in (('res', res), ('AndroidManifest.xml', res), ('smali', sm), ('smali_classes2', sm), ('smali_classes3', sm)):
        src = os.path.join(PATCH, 'files', sub)
        if os.path.isdir(src): copy_tree(src, os.path.join(tree, sub))
        elif os.path.isfile(src): shutil.copy(src, os.path.join(tree, sub))

    # --- версия мода: код оригинала*100 + ревизия патча (чтобы доработки приходили как обновления)
    rev = int(open(os.path.join(PATCH, 'rev.txt')).read().strip())
    yml = os.path.join(res, 'apktool.yml')
    y = open(yml, encoding='utf-8').read()
    m = re.search(r"versionCode: '?(\d+)'?", y)
    if not m: sys.exit('versionCode не найден в apktool.yml')
    newcode = int(m.group(1)) * 100 + rev
    y = y.replace(m.group(0), f"versionCode: '{newcode}'", 1)
    open(yml, 'w', encoding='utf-8').write(y)
    print('versionCode мода:', newcode)

    # --- ссылка на проверку обновлений -> наш репозиторий
    if ARGS.update_url:
        p = os.path.join(res, 'res/values/arrays.xml')
        s = open(p, encoding='utf-8').read()
        s2 = re.sub(r'(<string-array name="update_urls">\s*<item>)[^<]*(</item>)', r'\g<1>' + ARGS.update_url + r'\g<2>', s)
        if s2 == s: sys.exit('update_urls не найден')
        open(p, 'w', encoding='utf-8').write(s2)

    # --- переименование пакета
    if ARGS.package and ARGS.package != OLD_PKG:
        for rel in ('AndroidManifest.xml', 'res/xml/searchable.xml', 'res/values/strings.xml'):
            p = os.path.join(res, rel)
            s = open(p, encoding='utf-8').read()
            s = re.sub(re.escape(OLD_PKG) + r'(?![\w])', ARGS.package, s)
            open(p, 'w', encoding='utf-8').write(s)

    # --- сборка
    res_apk, sm_apk = os.path.join(work, 'res.apk'), os.path.join(work, 'smali.apk')
    apktool('b', sm, '-o', sm_apk)
    apktool('b', res, '-o', res_apk)

    r, s, o = zipfile.ZipFile(res_apk), zipfile.ZipFile(sm_apk), zipfile.ZipFile(ARGS.apk)
    out = zipfile.ZipFile(ARGS.out, 'w', zipfile.ZIP_DEFLATED)
    seen = set()
    for i in r.infolist():
        n = i.filename
        if n.startswith('META-INF/') and re.search(r'\.(RSA|DSA|EC|SF|MF)$', n): continue
        if n in ('classes.dex', 'classes3.dex'): d = s.read(n)
        elif n == 'classes2.dex': d = o.read(n)
        else: d = r.read(n)
        if n.endswith('.dex'): check_dex(d, n)
        out.writestr(i, d, compress_type=i.compress_type); seen.add(n)
    for n in ('classes.dex', 'classes2.dex', 'classes3.dex'):
        if n not in seen: sys.exit(f'нет {n} в сборке')
    # --- дополнительные dex мода (новый главный экран): следующий свободный номер
    num = 2
    while f'classes{num}.dex' in seen: num += 1
    for f in sorted(glob.glob(os.path.join(PATCH, 'dex', '*.dex'))):
        d = open(f, 'rb').read(); check_dex(d, os.path.basename(f))
        out.writestr(f'classes{num}.dex', d, compress_type=zipfile.ZIP_DEFLATED); print('добавлен', os.path.basename(f), '->', f'classes{num}.dex'); num += 1
    out.close()
    print('Собрано:', ARGS.out)

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--apk', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--work', default='/tmp/stbwork')
    ap.add_argument('--apktool', default='apktool.jar')
    ap.add_argument('--package', default=None)
    ap.add_argument('--update-url', dest='update_url', default=None)
    ARGS = ap.parse_args()
    main()
