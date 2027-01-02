"""Session-local recommendations from the installed skill index, never attached file text."""
from __future__ import annotations

import re
from pathlib import Path

_RULES = {
    'laravel': r'laravel|eloquent|artisan|blade',
    'ui-ux': r'ui[ /-]?ux|redesign|dashboard|mobile layout|user interface|accessibility',
    'web-developer': r'frontend|responsive|css|react|vue|html|mobile dashboard',
    'database': r'sql|postgres(?:ql)?|sqlite|database|query plan|queries|schema migration',
    'cybersecurity': r'security review|hardening|review security|secure defaults',
    'jebat-harness': r'jebat harness|pencak',
}


class AutoSkills:
    def __init__(self):
        self.mode = 'on'
        self.reasons = {}
        self.excluded = set()

    def removed(self, name):
        self.excluded.add(name)
        self.reasons.pop(name, None)

    def manual(self, name):
        self.excluded.discard(name)
        self.reasons[name] = 'selected manually'

    def why(self, active):
        return '\n'.join(f"{name}: {self.reasons.get(name, 'selected at launch')}" for name in active) or 'No skills loaded.'

    @staticmethod
    def _trusted(skills, name):
        # Front matter can override metadata, so validate the actual resolved file.
        if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', name):
            return False
        path, source = skills._find_skill(name)
        if not path or path.is_symlink() or not path.is_file():
            return False
        roots = (skills.skills_dir,) if source == 'installed' else (
            skills._WORKSPACE_DIR / 'skills', skills._WORKSPACE_DIR / 'jebat-tokguru' / 'skills')
        return any(not root.is_symlink() and path.resolve().is_relative_to(root.resolve()) for root in roots)

    def apply(self, prompt, agent, skills, confirm):
        if self.mode == 'off' or not skills or not prompt:
            return []
        text = prompt.casefold()
        if re.search(r"\b(?:do not|don't|no|without|skip) (?:auto[- ]?)?(?:load(?:ing)? )?skills?\b", text):
            return []
        matches = []
        for name, _ in skills.list_skills():
            if name in self.excluded or name in agent.active_skill_names:
                continue
            if name not in _RULES and not re.search(r'\b(?:use|load|apply)\s+(?:the\s+)?' + re.escape(name.lower()) + r'\b', text):
                continue
            pattern = _RULES.get(name, re.escape(name.lower()))
            match = re.search(r'(?<![\w-])(?:' + pattern + r')(?![\w-])', text)
            reason = f'matched “{match[0]}”' if match else ''
            if name == 'laravel' and not reason and re.search(r'\b(route|controller|migration|auth|login)\b', text) and Path('artisan').is_file():
                reason = 'Laravel project (artisan) and a backend task'
            if reason and self._trusted(skills, name):
                matches.append((match.start() if match else len(text), name, reason))
        chosen = []
        for _, name, reason in sorted(matches):
            trial = [*agent.active_skill_names, *(n for n, _ in chosen), name]
            if any(n == name for n, _ in skills.context_skills(trial)):
                chosen.append((name, reason))
            if len(chosen) == 2:
                break
        if chosen and self.mode == 'ask' and not confirm('Load skills: ' + ', '.join(n for n, _ in chosen) + '?'):
            return []
        self.reasons.update(chosen)
        agent.active_skill_names.extend(n for n, _ in chosen)
        return chosen
