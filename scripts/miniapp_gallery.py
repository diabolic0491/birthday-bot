"""Index synthetic browser artifacts; never reads DB or user files."""
from html import escape
from pathlib import Path
import json

def main(root=Path('artifacts/miniapp')):
    root.mkdir(parents=True,exist_ok=True)
    files=sorted(p.name for p in root.glob('*.png'))
    figures=''.join(f'<figure><a href="{escape(name)}"><img loading="lazy" src="{escape(name)}" alt="{escape(name)}"></a><figcaption>{escape(name)}</figcaption></figure>' for name in files)
    root.joinpath('index.html').write_text('<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BirthdAI — синтетические экраны</title><style>body{font:16px system-ui;margin:32px;background:#f7f8fa;color:#171717}main{display:flex;flex-wrap:wrap;gap:24px}figure{margin:0;width:320px}img{width:100%;height:auto;border-radius:12px}figcaption{padding:12px 0}</style><h1>BirthdAI — снимки тестового runner</h1><p>Только синтетические данные. Проверка Telegram-клиентов и ручная приёмка отдельно.</p><main>'+figures+'</main></html>',encoding='utf-8')
    root.joinpath('manifest.json').write_text(json.dumps({'synthetic_only':True,'screenshots':files},ensure_ascii=False,indent=2)+'\n')
    print(f'{len(files)} synthetic screenshots indexed')

if __name__=='__main__':
    main()
    if Path('artifacts/admin-v2').exists():main(Path('artifacts/admin-v2'))
    if Path('artifacts/admin-p1').exists():main(Path('artifacts/admin-p1'))
