"""Reject known fixable HIGH/CRITICAL findings, retain the unfiltered scan and SBOM."""
import json
from pathlib import Path
import sys


def main(directory):
    blocked = []
    for image in ('backend', 'web', 'postgres'):
        report = json.loads((directory / f'{image}.json').read_text())
        for result in report.get('Results') or []:
            for finding in result.get('Vulnerabilities') or []:
                if finding['Severity'] in {'HIGH', 'CRITICAL'} and finding.get('FixedVersion'):
                    blocked.append(f"{image}: {result.get('Target', '?')}: {finding['VulnerabilityID']} "
                                   f"({finding['PkgName']} {finding['InstalledVersion']} → {finding['FixedVersion']})")
    for item in sorted(set(blocked)):
        print(item)
    return bool(blocked)


if __name__ == '__main__':
    sys.exit(main(Path(sys.argv[1])))
