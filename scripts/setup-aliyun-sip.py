"""Configure an Aliyun SIP handset (Clink exten) through the aliyun CLI.

Environment (see .env.example): PV_ALIYUN_CLI, PV_ALIYUN_ENTERPRISE_ID,
PV_ALIYUN_EXTEN_NUMBER, PV_ALIYUN_EXTEN_PASSWORD, PV_ALIYUN_AREA_CODE,
PV_ALIYUN_EXTEN_TYPE, PV_ALIYUN_DRY_RUN.

Usage: python scripts/setup-aliyun-sip.py [--dry-run] [--exten 8001]
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/phone-console'))
from aliyun_cli import AliyunCliError, run_cli  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description='阿里云 SIP 话机配置（aliyun CLI）')
    parser.add_argument('--dry-run', action='store_true', help='仅构造命令，不实际调用 API')
    parser.add_argument('--exten', help='SIP 分机号（3-6 位），缺省读 PV_ALIYUN_EXTEN_NUMBER')
    args = parser.parse_args()

    dry_run = args.dry_run or os.getenv('PV_ALIYUN_DRY_RUN', '') in ('1', 'true', 'True')
    binary = os.getenv('PV_ALIYUN_CLI', 'aliyun')
    exten = args.exten or os.getenv('PV_ALIYUN_EXTEN_NUMBER')
    params = {
        'enterprise_id': os.getenv('PV_ALIYUN_ENTERPRISE_ID') or None,
        'exten_number': exten,
        'password': os.getenv('PV_ALIYUN_EXTEN_PASSWORD') or None,
        'area_code': os.getenv('PV_ALIYUN_AREA_CODE', '021'),
        'type': os.getenv('PV_ALIYUN_EXTEN_TYPE', '1'),
        'allow': 5,  # alaw,ulaw（G.711）：与引擎 PCM16 互转开销最小
        'is_direct': 1,
        'jitt_buffer': 1,
    }
    missing = [k for k, v in params.items() if v is None]
    if missing:
        raise SystemExit(f'Missing configuration: {", ".join(missing)} (see .env.example PV_ALIYUN_*)')
    try:
        created = run_cli('dyvmsapi', 'clink-create-exten', params, binary=binary, dry_run=dry_run)
        print('clink-create-exten ok' if not created else created)
        listed = run_cli('dyvmsapi', 'clink-list-extens',
                         {'enterprise_id': params['enterprise_id'], 'limit': 50},
                         binary=binary, dry_run=dry_run)
        print('clink-list-extens ok' if not listed else listed)
    except AliyunCliError as error:
        raise SystemExit(f'aliyun cli failed: {error}') from error
    print('SIP handset ready; codec alaw,ulaw; engine side joins via callback (docs/ALIYUN_SIP.md)')


if __name__ == '__main__':
    main()
