"""Private, single-use Linux worker. Run with isolated Python, no site scripts.

No imports from the application. OS confinement and limits are mandatory even
for parsing. The language subset is an additional guard, not the OS boundary.
"""
import ast
import builtins
from collections import Counter, defaultdict
import ctypes
from datetime import date, datetime, timedelta
import errno
import itertools
import json
import math
import os
import re
import resource
import statistics
import sys
from types import SimpleNamespace


def _confine():
    if not sys.platform.startswith('linux') or not sys.flags.isolated or not sys.flags.no_site:
        raise RuntimeError
    for kind, limit in ((resource.RLIMIT_CPU, 3), (resource.RLIMIT_AS, 512 << 20),
                        (resource.RLIMIT_FSIZE, 0), (resource.RLIMIT_CORE, 0),
                        (resource.RLIMIT_NPROC, 0)):
        resource.setrlimit(kind, (limit, limit))
    # Leave headroom for the bot on a small shared server, without raising
    # the 512 MiB address-space ceiling on hosts with more available RAM.
    with open('/proc/meminfo', 'rb') as info:
        available = next(int(line.split()[1]) * 1024 for line in info if line.startswith(b'MemAvailable:'))
    if available < 128 << 20:
        raise MemoryError
    heap = min(512 << 20, available // 2)
    resource.setrlimit(resource.RLIMIT_DATA, (heap, heap))
    # Load only trusted stdlib dependencies before closing filesystem access.
    datetime.strptime('2026-01-01', '%Y-%m-%d')
    lib = ctypes.CDLL('libseccomp.so.2')
    ptr, uint, cint = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int
    lib.seccomp_init.argtypes = [uint]
    lib.seccomp_init.restype = ptr
    lib.seccomp_rule_add.argtypes = [ptr, uint, cint, ctypes.c_uint]
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_load.argtypes = [ptr]
    lib.seccomp_release.argtypes = [ptr]
    lib.seccomp_release.restype = None
    if os.geteuid() == 0:
        os.setgroups([])
        os.setgid(65534)
        os.setuid(65534)
    os.environ.clear()
    # libseccomp enables no_new_privs. No paths, new descriptors, network,
    # signalling other processes, exec, fork, tracing or privilege changes.
    ctx = lib.seccomp_init(0x00050000 | errno.EPERM)  # SCMP_ACT_ERRNO
    if not ctx:
        raise RuntimeError
    try:
        for name in (b'read write close fstat brk mmap munmap mremap mprotect madvise '
                     b'rt_sigaction rt_sigreturn rt_sigprocmask sigaltstack futex '
                     b'clock_gettime gettimeofday getpid gettid getrandom '
                     b'exit exit_group').split():
            nr = lib.seccomp_syscall_resolve_name(name)
            if nr < 0 or lib.seccomp_rule_add(ctx, 0x7fff0000, nr, 0):  # SCMP_ACT_ALLOW
                raise RuntimeError
        if lib.seccomp_load(ctx):
            raise RuntimeError
    finally:
        lib.seccomp_release(ctx)


_ALLOWED = ('len sum min max round abs sorted reversed enumerate zip map filter any all '
            'int float str bool list dict set tuple range isinstance').split()
_DENIED = set(('open exec eval compile __import__ getattr setattr delattr globals locals vars '
               'input breakpoint help memoryview').split())
_FORBIDDEN = (ast.Import, ast.ImportFrom, ast.ClassDef, ast.Global, ast.Nonlocal,
              ast.With, ast.AsyncWith, ast.AsyncFunctionDef, ast.Await, ast.Try,
              ast.Match, ast.Delete)


def _compile(source):
    if type(source) is not str or not 0 < len(source.strip()) or len(source) > 6000:
        raise ValueError
    tree = ast.parse(source, filename='<analysis>', mode='exec')
    for node in ast.walk(tree):
        if (isinstance(node, _FORBIDDEN)
                or isinstance(node, ast.Name) and (node.id.startswith('__') or node.id in _DENIED)
                or isinstance(node, ast.Attribute) and (not isinstance(node.ctx, ast.Load)
                    or node.attr.startswith('_') or node.attr in ('format', 'format_map'))
                or isinstance(node, ast.FunctionDef) and (node.decorator_list or node.name.startswith('__'))):
            raise PermissionError
    return compile(tree, '<analysis>', 'exec', dont_inherit=True)


def _module(module, keys):
    return SimpleNamespace(**{k: getattr(module, k) for k in keys if not k.startswith('_')})


def _evaluate(request):
    try:
        program = _compile(request['code'])
    except SyntaxError as exc:
        return {'error': 'SyntaxError', 'line': exc.lineno}
    except PermissionError:
        return {'error': 'Policy'}
    except (TypeError, ValueError, RecursionError):
        return {'error': 'SyntaxError'}
    data = request['data']
    count = len(data['guests'])
    scope = dict(
        __builtins__={name: getattr(builtins, name) for name in _ALLOWED},
        DATA=data, Counter=Counter, defaultdict=defaultdict,
        date=date, datetime=datetime, timedelta=timedelta,
        statistics=_module(statistics, statistics.__all__),
        math=_module(math, dir(math)), itertools=_module(itertools, dir(itertools)),
        re=_module(re, 'compile search match fullmatch findall finditer split sub subn escape IGNORECASE I M S'.split()),
    )
    try:
        exec(program, scope, scope)  # Only here, after the OS filter and AST checks.
    except Exception as exc:
        tb = exc.__traceback__
        line = None
        while tb:
            if tb.tb_frame.f_code.co_filename == '<analysis>':
                line = tb.tb_lineno
            tb = tb.tb_next
        return {'error': type(exc).__name__, 'line': line}
    result, ids = scope.get('RESULT'), scope.get('GUEST_IDS', [])
    if type(result) is not dict or type(ids) is not list:
        return {'error': 'Shape'}
    seen = set()
    ordered = []
    for gid in ids:
        if type(gid) is int and 1 <= gid <= count and gid not in seen:
            seen.add(gid)
            ordered.append(gid)
    try:
        if len(json.dumps(result, allow_nan=False, ensure_ascii=False, separators=(',', ':')).encode()) > 15 * 1024:
            return {'error': 'Size'}
        return {'result': result, 'ids': ordered, 'selected': 'GUEST_IDS' in scope}
    except (ValueError, TypeError, OverflowError, RecursionError):
        return {'error': 'Shape'}


def main():
    _confine()
    try:
        request = json.load(sys.stdin.buffer)
        out = json.dumps(_evaluate(request), ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
        if len(out) > 512 * 1024:
            out = b'{"error":"Size"}'
    except BaseException:
        out = b'{"error":"RuntimeError"}'
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()


if __name__ == '__main__':
    main()
