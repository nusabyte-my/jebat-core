"""Session agent selection. Only explicitly selected profiles affect the chat."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    name: str
    instructions: str
    description: str
    tools: frozenset[str] | None
    mode: str = 'code'


_READ = frozenset({'list_dir', 'read_file', 'search_files'})
ACCESS = {
    'read': ('Read files', 'List, read and search files. No shell or writes.', _READ),
    'chat': ('Chat only', 'Respond without calling tools.', frozenset()),
    'edit': ('Edit files', 'Read and write files. No shell.', _READ | {'write_file'}),
    'session': ('Session tools', 'Use the session defaults, including shell if enabled.', None),
}


class ChatAgents:
    def __init__(self, agent, home):
        from jebat_cli_new.jebat import AGENT_PROFILES, MODES

        self.agent = agent
        self.home = home / 'chat-agents'
        limit = agent.allowed_tools
        self.limit = frozenset(limit) if limit is not None else None
        self.profiles = {'code': Profile('Code', '', MODES['code']['desc'], None)}
        for key, spec in AGENT_PROFILES.items():
            if key not in MODES:
                self.profiles[key] = Profile(spec['name'], spec['system'], spec['desc'], frozenset(spec['tools']))
        for key, spec in MODES.items():
            if key != 'code':
                self.profiles[key] = Profile(spec['name'], '', spec['desc'], frozenset(spec['tools']), key)
        self.builtins = set(self.profiles)
        self.invalid = []
        for path in sorted(self.home.glob('*.json')):
            try:
                if path.is_symlink() or not path.is_file() or path.stat().st_size > 32768:
                    raise ValueError('Invalid profile file')
                data = json.loads(path.read_text(encoding='utf-8'))
                if not isinstance(data, dict) or path.stem != self.key(data.get('name')):
                    raise ValueError('Profile name must match its filename')
                self.profiles[path.stem] = self._custom(data['name'], data.get('instructions'), data.get('access'))
            except (OSError, ValueError, RecursionError):
                self.invalid.append(path.name)

    @property
    def current(self):
        return self.agent.profile_name or self.agent.mode

    @property
    def label(self):
        profile = self.profiles.get(self.current)
        return profile.name if profile else self.current

    def key(self, name):
        if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9 _-]{0,31}', name) or name != name.strip():
            raise ValueError('Start with a letter. Use up to 32 letters, numbers, spaces, - or _.')
        key = '-'.join(name.lower().split())
        if key in self.profiles or key in {'new', 'list', 'create'}:
            raise ValueError('That name is already in use. Choose another name.')
        return key

    @staticmethod
    def _custom(name, instructions, access):
        ChatAgents.validate_instructions(instructions)
        if not isinstance(access, str) or access not in ACCESS:
            raise ValueError('Choose a tool access level.')
        title, _, tools = ACCESS[access]
        return Profile(name, instructions, f'{title} · {instructions.splitlines()[0]}', tools)

    @staticmethod
    def validate_instructions(instructions):
        if not isinstance(instructions, str) or not instructions.strip() or len(instructions) > 2000:
            raise ValueError('Enter 1 to 2,000 characters describing the job.')
        if any(not ch.isprintable() and ch not in '\n\t' for ch in instructions):
            raise ValueError('Remove control characters from the instructions.')

    def create(self, name, instructions, access):
        key = self.key(name)
        profile = self._custom(name, instructions, access)
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.home / f'{key}.json'
        data = json.dumps(dict(name=name, instructions=instructions, access=access), ensure_ascii=False, indent=2)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raise ValueError('A file already exists for this name. Choose another name.') from None
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                stream.write(data + '\n')
        except OSError:
            path.unlink(missing_ok=True)
            raise
        self.profiles[key] = profile
        return key

    def permissions(self, tools):
        if tools is None:
            return self.limit
        return tools if self.limit is None else tools & self.limit

    def select(self, key):
        profile = self.profiles[key]
        self.agent.profile_name = key if key != profile.mode else ''
        self.agent.mode = profile.mode
        self.agent.system_prompt = profile.instructions
        allowed = self.permissions(profile.tools)
        self.agent.allowed_tools = None if allowed is None else set(allowed)
