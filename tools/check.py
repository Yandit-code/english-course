#!/usr/bin/env python3
"""check.py: проверка репозитория Engladder. Запуск из корня репозитория: python3 tools/check.py
Ничего не меняет, только печатает отчёт. Код возврата 1, если есть ошибки (GitHub Actions покажет красный крестик).
Что проверяется:
  1. index.html: все файлы из тегов <script src> и <link> существуют, нет повторов, порядок (core первым, app.js последним).
  2. Лишние файлы: .js в корне или в js/, не подключённые в index.html (забыли строку script или файл положили не туда).
  3. Синтаксис каждого подключённого .js (нужен node; без него шаг пропускается).
  4. Данные (в node): юниты U, упражнения, банк TB (индексы ответов, пояснения, метки, повторы, форма ответов), словарь G, справочник, карта уровней PL.
  5. Нет внешних ресурсов (CDN, внешние картинки, fetch).
  6. Сборка единого файла tools/build_single.py проходит.
Заметка для Claude: это зеркало проверок course-qa-gate, но для структуры js/data/*; править точечно."""
import os, re, sys, json, shutil, subprocess, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
errors, warns = [], []


def err(m): errors.append(m)
def warn(m): warns.append(m)


def rd(p):
    try:
        with open(os.path.join(ROOT, p), encoding='utf-8') as f:
            return f.read()
    except UnicodeDecodeError:
        err('%s: файл не в кодировке UTF-8' % p)
        return ''
    except FileNotFoundError:
        err('%s: файл не найден' % p)
        return ''


# ---------- 1. index.html
html = rd('index.html')
scripts = re.findall(r'<script src="([^"]+)"></script>', html)
styles = re.findall(r'<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"', html)
if not scripts:
    err('index.html: нет тегов <script src=...>')
seen = set()
for s in scripts:
    if s in seen:
        err('index.html: файл %s подключён дважды' % s)
    seen.add(s)
    if not os.path.isfile(os.path.join(ROOT, s)):
        err('index.html: файл %s указан, но его нет в репозитории (проверьте путь и имя)' % s)
for s in styles:
    if not s.startswith('http') and not os.path.isfile(os.path.join(ROOT, s)):
        err('index.html: стиль %s указан, но файла нет' % s)
if scripts:
    if scripts[0] != 'js/data/core.js':
        err('index.html: первым должен идти js/data/core.js (сейчас %s)' % scripts[0])
    if scripts[-1] != 'js/app.js':
        err('index.html: последним должен идти js/app.js (сейчас %s)' % scripts[-1])
    idx = {s: i for i, s in enumerate(scripts)}
    fin = idx.get('js/data/units-finish.js')
    if fin is None:
        err('index.html: нет js/data/units-finish.js')
    else:
        for s, i in idx.items():
            if '/units/' in s and i > fin:
                err('index.html: %s стоит после units-finish.js (юнит нужно подключить раньше)' % s)
    for need in ('js/data/glossary.js', 'js/data/reference.js', 'js/data/levels.js'):
        if need not in idx:
            err('index.html: нет %s' % need)
        elif idx[need] > len(scripts) - 1:
            err('index.html: %s стоит после app.js' % need)
    for s in scripts:
        if '/bank/' in s and idx[s] < idx.get('js/data/levels.js', 0):
            warn('index.html: банк %s стоит раньше levels.js (порядок не критичен, но лучше после)' % s)

# ---------- 2. лишние файлы
for name in os.listdir(ROOT):
    if name.endswith('.js') and name not in ('service-worker.js', 'sw.js'):
        err('Лишний файл в корне репозитория: %s (данные и логика лежат в js/; удалите или перенесите)' % name)
for base, dirs, files in os.walk(os.path.join(ROOT, 'js')):
    for f in files:
        rel = os.path.relpath(os.path.join(base, f), ROOT).replace(os.sep, '/')
        if f.endswith('.js') and rel not in seen:
            err('Файл %s не подключён в index.html (забыли строку <script src="%s"></script> или файл лежит не там)' % (rel, rel))

# ---------- 3. синтаксис JS
node = shutil.which('node')
if not node:
    warn('node не найден: синтаксис JS и проверка данных пропущены (установите Node.js или запустите проверку в GitHub)')
else:
    for s in scripts:
        p = os.path.join(ROOT, s)
        if os.path.isfile(p):
            r = subprocess.run([node, '--check', p], capture_output=True, text=True)
            if r.returncode != 0:
                lines = r.stderr.strip().splitlines()
                msg = next((l for l in lines if 'Error' in l and not l.startswith('Node.js')), lines[0] if lines else '?')
                where = next((l for l in lines if l.startswith(('/', 'file:')) and ':' in l), '')
                err('Синтаксическая ошибка в %s: %s %s' % (s, msg.strip(), ('(' + where.split('/')[-1] + ')') if where else ''))

# ---------- 4. данные
NODE_CHECK = r'''
const vm=require('vm'),fs=require('fs');
const files=process.argv.slice(1);
const ctx=vm.createContext({});
const R={errors:[],warns:[],info:{}};
const E=m=>R.errors.push(m),W=m=>R.warns.push(m);
for(const f of files){try{vm.runInContext(fs.readFileSync(f,'utf8'),ctx,{filename:f})}catch(e){E('Ошибка выполнения '+f+': '+e.message)}}
const get=x=>{try{return vm.runInContext(x,ctx)}catch(e){return undefined}};
const nz=s=>s.toLowerCase().replace(/[’'`]/g,"’").replace(/[.!?,]/g,"").replace(/\s+/g," ").trim();
const U=get('U'),TB=get('TB'),G=get('G'),PL=get('PL');
const SK=['gr','vo','rd','li','wr'];
if(!Array.isArray(U)||!U.length){E('U пуст или не создан (проверьте core.js и файлы units/)')}
else{
  const ids={};
  U.forEach((u,i)=>{
    const nm=u.id||('юнит #'+(i+1));
    if(!u.id)E(nm+': нет id (units-finish.js не отработал?)');else{if(ids[u.id])E('Повтор id '+u.id);ids[u.id]=1}
    ['t','ex','q','sp'].forEach(k=>{if(!u[k])E(nm+': нет поля '+k)});
    if(!u.r){['v','ph','dl','dt'].forEach(k=>{if(!u[k])E(nm+': нет поля '+k)});if(!u.rd||!u.rt)W(nm+': нет текста для чтения (rd/rt)')}
    if(Array.isArray(u.q)){
      const n=u.q.length;
      if(!u.r&&n<12)W(nm+': упражнений '+n+' (нужно не меньше 12)');
      if(u.r&&n<28)W(nm+': упражнений '+n+' (в повторении нужно не меньше 28)');
      u.q.forEach((q,j)=>{
        const w=nm+', упражнение '+(j+1);
        if(!q.q)E(w+': нет текста вопроса');
        if(!q.e)E(w+': нет пояснения');
        if(q.c){
          if(!Array.isArray(q.o)||q.o.length<2)E(w+': у выбора меньше двух вариантов');
          else{
            if(!Number.isInteger(q.a)||q.a<0||q.a>=q.o.length)E(w+': неверный индекс правильного ответа');
            if(new Set(q.o).size!=q.o.length)E(w+': одинаковые варианты ответа');
          }
        }else if(q.t){
          if(!Array.isArray(q.a)||!q.a.length)E(w+': нет списка ответов');
          else q.a.forEach(a=>{if(typeof a!=='string'||a!==nz(a))E(w+': ответ «'+a+'» не в нормальной форме (строчные буквы, апостроф ’, без . ! ? ,)')});
        }else E(w+': задание не помечено ни c:1 (выбор), ни t:1 (ввод)');
      });
    }
  });
  R.info.units=U.length;
  // банк
  if(!Array.isArray(TB))E('TB не создан (core.js)');
  else{
    const uq={},sq={},cnt={};
    U.forEach(u=>(u.q||[]).forEach(x=>{if(x.q)uq[x.q.toLowerCase()]=1}));
    TB.forEach((q,i)=>{
      const w='Банк №'+(i+1)+(q.u?' ('+q.u+')':'');
      if(!q.u||!q.l||!q.s||!q.d)E(w+': не хватает меток u, l, s, d');
      else{
        if(!ids[q.u])E(w+': юнит '+q.u+' не существует');
        if(SK.indexOf(q.s)<0)E(w+': метка навыка «'+q.s+'» неизвестна');
        cnt[q.u]=(cnt[q.u]||0)+1;
      }
      if(!q.q)E(w+': нет текста вопроса');
      else{
        const k=q.q.toLowerCase();
        if(sq[k])E(w+': такой вопрос уже есть в банке («'+q.q.slice(0,50)+'…»)');
        if(uq[k])E(w+': совпадает с упражнением юнита («'+q.q.slice(0,50)+'…»)');
        sq[k]=1;
      }
      if(!q.e)E(w+': нет пояснения');
      if(q.c){
        if(!Array.isArray(q.o)||q.o.length<2)E(w+': у выбора меньше двух вариантов');
        else{
          if(!Number.isInteger(q.a)||q.a<0||q.a>=q.o.length)E(w+': неверный индекс правильного ответа');
          if(new Set(q.o).size!=q.o.length)E(w+': одинаковые варианты ответа');
        }
      }else if(q.t){
        if(!Array.isArray(q.a)||!q.a.length)E(w+': нет списка ответов');
        else q.a.forEach(a=>{if(typeof a!=='string'||a!==nz(a))E(w+': ответ «'+a+'» не в нормальной форме')});
      }else E(w+': задание не помечено c:1 или t:1');
    });
    U.filter(u=>!u.r).forEach(u=>{
      const n=cnt[u.id]||0;
      if(n===0)W(u.id+': в банке нет заданий');
      else if(n<3)E(u.id+': в банке только '+n+' заданий (тест берёт по 3)');
      else if(n<10)W(u.id+': в банке '+n+' заданий (цель — не меньше 10)');
    });
    R.info.bank=TB.length;
  }
  // словарь: слова из v, ph, dl, rd должны быть в G
  if(!G||typeof G!=='object')E('G (словарь) не создан (glossary.js)');
  else{
    const miss={},acc={};
    const add=(s,w)=>{(String(s).replace(/<[^>]+>/g,' ').match(/[A-Za-zÀ-ÿ’']+/g)||[]).forEach(x=>{
      const k=x.toLowerCase().replace(/'/g,'’');if(/^[’]+$/.test(k))return;if(G[k])return;
      const base=k.normalize('NFD').replace(/[\u0300-\u036f]/g,'');
      if(base!==k&&G[base])(acc[k]=acc[k]||[]).push(w);else(miss[k]=miss[k]||[]).push(w)})};
    U.forEach(u=>{
      (u.v||[]).forEach(p=>add(p[0],u.id));(u.ph||[]).forEach(p=>add(p[0],u.id));
      if(u.dl)add(u.dl.replace(/— /g,' '),u.id);if(u.rd)add(u.rd,u.id);
    });
    const ak=Object.keys(acc);
    if(ak.length)W('Слова с акцентом не кликаются (gl() в app.js не учитывает такие буквы): '+ak.map(k=>k+' ['+acc[k][0]+']').join(', '));
    const ks=Object.keys(miss);
    R.info.glossary=Object.keys(G).length;
    if(ks.length)E('В словаре G нет слов ('+ks.length+'): '+ks.slice(0,40).map(k=>k+' ['+miss[k][0]+']').join(', ')+(ks.length>40?' …':''));
  }
}
const r0=get('typeof ref0==="function"?ref0():null');
if(typeof r0!=='string'||r0.indexOf('<h3>')<0)E('ref0() (справочник) не работает: проверьте js/data/reference.js');
if(!Array.isArray(PL)||PL.length<4)E('PL (карта уровней) не создан или неполный: проверьте js/data/levels.js');
console.log(JSON.stringify(R));
'''
data_files = [s for s in scripts if s.startswith('js/data/') and os.path.isfile(os.path.join(ROOT, s))]
info = {}
if node and data_files:
    r = subprocess.run([node, '-e', NODE_CHECK] + [os.path.join(ROOT, s) for s in data_files], capture_output=True, text=True)
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1])
        errors.extend(res['errors'])
        warns.extend(res['warns'])
        info = res.get('info', {})
    except Exception:
        err('Не удалось выполнить проверку данных: %s' % (r.stderr.strip()[-300:] or r.stdout[-300:]))

# ---------- 5. внешние ресурсы
ext_patterns = [
    (r'<(?:script|img|iframe|link|source)[^>]+(?:src|href)\s*=\s*["\']https?://', 'внешний ресурс в теге'),
    (r'url\(\s*["\']?https?://', 'внешний ресурс в CSS'),
    (r'@import', '@import в CSS'),
    (r'\bfetch\s*\(', 'вызов fetch (курс должен работать без сети)'),
    (r'XMLHttpRequest', 'XMLHttpRequest (курс должен работать без сети)'),
]
targets = ['index.html'] + ['css/' + f for f in (os.listdir(os.path.join(ROOT, 'css')) if os.path.isdir(os.path.join(ROOT, 'css')) else []) if f.endswith('.css')] + [s for s in scripts if os.path.isfile(os.path.join(ROOT, s))]
for t in targets:
    txt = rd(t)
    for pat, what in ext_patterns:
        if re.search(pat, txt):
            err('%s: %s' % (t, what))

# ---------- 6. сборка единого файла
if os.path.isfile(os.path.join(ROOT, 'tools', 'build_single.py')):
    out = os.path.join(tempfile.gettempdir(), 'engladder_check_single.html')
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'build_single.py'), out], capture_output=True, text=True)
    if r.returncode != 0:
        err('tools/build_single.py не отработал: %s' % (r.stderr.strip().splitlines() or ['?'])[-1])
else:
    warn('Нет tools/build_single.py: сборка единого файла не проверена')

# ---------- отчёт
print('Проверка репозитория Engladder')
print('Подключено скриптов: %d; юнитов: %s; заданий в банке: %s; слов в словаре: %s' % (len(scripts), info.get('units', '?'), info.get('bank', '?'), info.get('glossary', '?')))
print()
if errors:
    print('ОШИБКИ (%d):' % len(errors))
    for m in errors:
        print('  ✗ ' + m)
if warns:
    print('ПРЕДУПРЕЖДЕНИЯ (%d):' % len(warns))
    for m in warns:
        print('  ! ' + m)
if not errors:
    print('ИТОГ: ошибок нет' + (' (есть предупреждения)' if warns else ''))
sys.exit(1 if errors else 0)
