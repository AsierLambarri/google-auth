#!/usr/bin/env python3
"""Lightweight JSON CLI bridge for the KDE Plasma 6 Plasmoid (and scripting)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import otp_core  # noqa: E402


def _emit(payload: dict) -> int:
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if payload.get('ok', False) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description='Google Authenticator Secret Service CLI bridge')
    sub = parser.add_subparsers(dest='cmd', required=True)

    sub.add_parser('load', help='Load all accounts from Secret Service (KWallet / GNOME Keyring)')
    sub.add_parser('revision', help='Return current revision marker')

    inc = sub.add_parser('increment-hotp', help='Increment an HOTP account counter')
    inc.add_argument('account_id')

    mv = sub.add_parser('move', help='Move an account up (-1) or down (+1)')
    mv.add_argument('account_id')
    mv.add_argument('delta', type=int)

    rm = sub.add_parser('delete', help='Delete an account by ID')
    rm.add_argument('account_id')

    args = parser.parse_args()

    try:
        if args.cmd == 'revision':
            return _emit({'ok': True, 'revision': otp_core.read_revision_marker()})

        if args.cmd == 'load':
            accounts = otp_core.load_accounts()
            return _emit({
                'ok': True,
                'revision': otp_core.read_revision_marker(),
                'accounts': accounts,
            })

        if args.cmd == 'increment-hotp':
            accounts = otp_core.load_accounts()
            idx = next((i for i, a in enumerate(accounts) if a['id'] == args.account_id), -1)
            if idx == -1:
                return _emit({'ok': False, 'error': 'Account not found'})
            accounts[idx]['counter'] = int(accounts[idx].get('counter', 0)) + 1
            saved = otp_core.save_accounts(accounts, touch_marker=True)
            return _emit({
                'ok': True,
                'revision': otp_core.read_revision_marker(),
                'accounts': saved,
            })

        if args.cmd == 'move':
            accounts = otp_core.load_accounts()
            idx = next((i for i, a in enumerate(accounts) if a['id'] == args.account_id), -1)
            target = idx + args.delta
            if idx != -1 and 0 <= target < len(accounts):
                accounts[idx], accounts[target] = accounts[target], accounts[idx]
                accounts = otp_core.save_accounts(accounts, touch_marker=True)
            return _emit({
                'ok': True,
                'revision': otp_core.read_revision_marker(),
                'accounts': accounts,
            })

        if args.cmd == 'delete':
            accounts = otp_core.load_accounts()
            filtered = [a for a in accounts if a['id'] != args.account_id]
            saved = otp_core.save_accounts(filtered, touch_marker=True)
            return _emit({
                'ok': True,
                'revision': otp_core.read_revision_marker(),
                'accounts': saved,
            })

        return _emit({'ok': False, 'error': f'Unknown command: {args.cmd}'})
    except Exception as exc:
        return _emit({'ok': False, 'error': str(exc)})


if __name__ == '__main__':
    raise SystemExit(main())
