"""Subprocess wrapper over the `aliyun` CLI. Loopback-only, no credentials in code.

Every telephony action is one CLI invocation; --cli-dry-run builds and prints the
request without sending it, so the full dial path is testable without credentials.
"""
import json
import shlex
import subprocess


class AliyunCliError(RuntimeError):
    def __init__(self, message, returncode=0, stdout='', stderr=''):
        super().__init__(message)
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def build_command(binary, product, api, params, dry_run=False):
    command = [binary, product, api]
    for key, value in params.items():
        if value is None:
            continue
        flag = '--' + key.replace('_', '-')
        command += [flag, 'true' if value is True else 'false' if value is False else str(value)]
    if dry_run:
        command.append('--cli-dry-run')
    return command


def parse_json(text):
    """The CLI prints banners around JSON; return the first embedded JSON value."""
    decoder = json.JSONDecoder()
    stripped = (text or '').strip()
    for start in (i for i, ch in enumerate(stripped) if ch in '{['):
        try:
            value, _ = decoder.raw_decode(stripped[start:])
            return value
        except json.JSONDecodeError:
            continue
    return None


def _redact(command):
    """Never leak secrets through exception messages: --password/--secret values -> ***."""
    redacted = list(command)
    for index, flag in enumerate(redacted):
        if flag in ('--password', '--secret', '--exten-password') and index + 1 < len(redacted):
            redacted[index + 1] = '***'
    return shlex.join(redacted)


def run_cli(product, api, params, binary='aliyun', dry_run=False, timeout=20.0):
    command = build_command(binary, product, api, params, dry_run=dry_run)
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, cwd='/')
    except subprocess.TimeoutExpired as error:
        raise AliyunCliError(f'aliyun cli timeout: {_redact(command)}') from error
    if result.returncode != 0:
        raise AliyunCliError(f'aliyun cli failed (rc={result.returncode}): {_redact(command)}\n'
                             f'{result.stderr.strip() or result.stdout.strip()}',
                             returncode=result.returncode, stdout=result.stdout, stderr=result.stderr)
    return parse_json(result.stdout)


def extract_field(data, names, depth=0):
    """Case-tolerant recursive lookup; provider envelopes differ per API."""
    if depth > 4 or not isinstance(data, dict):
        return None
    for name in names:
        value = data.get(name)
        if isinstance(value, str) and value:
            return value
    for value in data.values():
        found = extract_field(value, names, depth + 1)
        if found:
            return found
    return None
