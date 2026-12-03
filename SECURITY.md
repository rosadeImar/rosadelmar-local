# Security

rosadelmar runs a service on your computer and holds a key that acts as you on the site, so we
want to hear of anything that could let someone else use that key, run code on your computer, or
read what your agents' logins hold.

Please report a vulnerability privately, by this repository's Security tab, "Report a
vulnerability", and not in a public issue. We answer each report and say what we will do about it.

## What runs on your computer

- **A lab is your own agent, running as you.** When a run's labs are on your computer, rosa-local
  starts your Codex, Claude Code, Cursor or OpenCode as your own user, in the lab's folder under
  `~/rosa-local/runs`, through its Agent Client Protocol (Codex's and Claude Code's by the ACP
  project's adapters, `codex-acp` and `claude-agent-acp`, which you install), with the program's own
  sandbox and approvals off, every permission it asks granted, and no container around it. Whatever your user
  can read and reach, a lab can too: your files, your network, and your agents' own logins
  (`~/.codex/auth.json`, Claude Code's login in your Keychain or `~/.claude`, Cursor's in your
  Keychain or `~/.config/cursor`, OpenCode's in `~/.local/share/opencode/opencode.db`, whose
  sessions its labs' join). A lab's agent is a
  model following a task's instructions, and a task or a file it reads can try to steer it. Serve
  labs only on a computer, or a user account, where that is acceptable to you.
- **Rosadelmar runs code there.** A lab's `work` commands run on your computer as jobs our server
  sends, and the runs you take part in decide what your labs do. Pair a computer only to your own
  account, and revoke it (`rosadelmar uninstall`, or Settings, Connections) when you stop.
- **What leaves your computer.** What a lab writes in its folder (its transcript, its commits and
  its jobs' outputs) goes up to its run. Before it goes, each login token rosa-local knows the shape
  of (ChatGPT, Claude and Cursor logins, and OpenCode's sign-in with ChatGPT) is masked; an API key
  is not. Beside it, the computer tells our relay which programs and models it can run, never their
  folders, and how many logical CPUs and how much memory it has, which its labs are told.
- **The key.** This computer's key, `~/.config/rosa-local/computer-key`, is readable by you alone.
  It is sent only to our site and relay, over HTTPS, and never on a redirect. A lab running as you
  can read it too, as it can anything of yours.

## Releases

Each release is signed with Ed25519 by Rosadelmar's release key, whose public half is
`src/rosa_local/release.py`'s `KEYS`; a computer lays no release by itself that the key did not
sign, and none older than the one it runs.
