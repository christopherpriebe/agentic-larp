# hello

A payoff app for [agentic-larp](https://pypi.org/project/agentic-larp/): what
launches after the agents ship.

    uv pip install -e .
    larp --play hello

The app lives in `src/hello/__init__.py`: a screen with `render`, `on_key`
and `tick`, driven by `run_loop`, and registered under the `agentic_larp.apps`
entry-point group in `pyproject.toml`. Press esc to leave.
