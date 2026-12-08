"""RC18G-F: conservative Linux cgroup-v2 admission check; no network."""
import os
from pathlib import Path, PurePosixPath

RESERVE_BYTES = 160 * 1024 * 1024


def required(env=os.environ):
    return env.get('SIMO_SECURITY_RESOURCE_GUARD') == 'true' or env.get('RENDER') == 'true'


def memory_state(*, membership=Path('/proc/self/cgroup'), mounts=Path('/proc/self/mountinfo'), mount_path=Path):
    """Check every visible ancestor with a finite limit; fail closed on ambiguity."""
    try:
        groups = [line[3:] for line in membership.read_text().splitlines() if line.startswith('0::')]
        if len(groups) != 1:
            return 'unavailable'
        group = PurePosixPath(groups[0])
        if not group.is_absolute() or '..' in group.parts:
            return 'unavailable'
        candidates = []
        for line in mounts.read_text().splitlines():
            left, sep, right = line.partition(' - ')
            if not sep or right.split()[0] != 'cgroup2':
                continue
            fields = left.split()
            root, logical_mount = PurePosixPath(fields[3]), PurePosixPath(fields[4])
            if '\\' in fields[3] or '\\' in fields[4] or not root.is_absolute() or not logical_mount.is_absolute() or '..' in root.parts or '..' in logical_mount.parts:
                continue
            mount = mount_path(fields[4])
            if not mount.is_absolute():
                continue
            try:
                rel = group.relative_to(root)
            except ValueError:
                continue
            candidates.append((len(root.parts), mount, mount.joinpath(*rel.parts)))
        if not candidates:
            return 'unavailable'
        # Prefer the widest visible hierarchy so ancestor limits are included.
        _, mount, node = min(candidates, key=lambda x: x[0])
        finite = False
        pressure = False
        while True:
            limit = (node / 'memory.max').read_text().strip()
            if limit != 'max':
                ceiling = int(limit)
                current = int((node / 'memory.current').read_text().strip())
                if ceiling <= 0 or current < 0:
                    return 'unavailable'
                finite = True
                if (current + RESERVE_BYTES) * 5 > ceiling * 4:
                    pressure = True
            if node == mount:
                break
            node = node.parent
        return ('pressure' if pressure else 'ready') if finite else 'unavailable'
    except (OSError, ValueError, IndexError, OverflowError):
        return 'unavailable'
