"""Reject test-only entries or credentials in the public build."""
from pathlib import Path

def main():
    root=Path('frontend/dist')
    assert root.joinpath('index.html').is_file(), 'Build frontend first'
    assert not root.joinpath('preview.html').exists(), 'Dev preview must not be public'
    assert not list(root.rglob('*.map')), 'Public sourcemaps are disabled'
    for path in root.rglob('*'):
        if path.is_file() and path.suffix in {'.js','.html','.css'}:
            text=path.read_text()
            assert not any(s in text for s in ('synthetic_test_token','MINIAPP_E2E','Синтетический preview')), 'Test entry in public bundle'
    print('Public bundle contains no test entry or synthetic credential')

if __name__=='__main__':
    main()
