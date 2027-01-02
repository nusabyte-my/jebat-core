"""One read-only console specialist. The parent supplies a private stdin payload."""
import json
import sys
from pathlib import Path

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jebat as cli


class Specialist(cli.Agent):
    def __init__(self, registry, role, limit):
        super().__init__(registry, ghost_mode=True)
        self.allowed_tools = {'read_file', 'search_files', 'list_dir'}
        self.instructions = cli.AGENT_PROFILES[role]['system']
        self.remaining = limit
        self.max_tool_rounds = 5
        self.use_memory = False

    def _tools_prompt(self):
        return super()._tools_prompt() + '\n' + self.instructions + '\nRead-only assignment. Report findings with file references.'

    def _run_tool(self, name, args):
        if name not in self.allowed_tools or not isinstance(args, dict):
            return 'BLOCKED: read-only workspace tools only'
        root = Path.cwd().resolve()
        try:
            path = (root / args.get('path', '.')).resolve()
        except (TypeError, OSError, ValueError, RuntimeError):
            return 'BLOCKED: invalid path'
        if not path.is_relative_to(root) or any(part.startswith('.') for part in path.relative_to(root).parts):
            return 'BLOCKED: use a non-hidden path inside the workspace'
        if name == 'read_file' and (not path.is_file() or path.stat().st_size > 1_000_000):
            return 'BLOCKED: expected a source file under 1 MB'
        return super()._run_tool(name, {**args, 'path': str(path)})

    def _complete_with(self, cfg, prompt, model, **kwargs):
        # Reserve input conservatively before each request; do not start another
        # round after spending the worker's share, even during provider retries.
        schemas = kwargs.get('tool_schemas') or []
        reserve = len(prompt.encode()) + len(json.dumps(schemas)) + 128
        if self.remaining <= reserve:
            raise cli.ProviderError('Swarm token budget exhausted')
        self.remaining -= reserve
        self.max_output_tokens = min(self.remaining, 4096)
        response = super()._complete_with(cfg, prompt, model, **kwargs)
        self.remaining -= max((response.tokens_used or 0) - reserve, len(response.text.encode()))
        return response


def main():
    data = json.load(sys.stdin)
    registry = cli.ProviderRegistry()
    cfg = registry.configs.get(data['provider'])
    if cfg is None or cfg.model != data['model']:
        print('Provider configuration changed. Restart the run.')
        return 1
    registry.active_id = cfg.id
    agent = Specialist(registry, data['role'], data['limit'])
    try:
        step = agent.step(data['task'])
    except cli.ProviderError as exc:
        print('Swarm budget exhausted.' if 'budget exhausted' in str(exc) else 'Provider request failed.')
        return 1
    if agent.truncated:
        print('Stopped at the tool-round limit without a final answer.')
        return 1
    print(step.response.text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
