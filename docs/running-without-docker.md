# Running Without Docker

Watch runs directly with Python as well as with Docker Compose.

**Requires:** Python 3.11 or newer, and a signal-cli daemon if you want approvals (see [setup.md](setup.md#step-2-set-up-approvals)).

```bash
git clone https://github.com/TIA568B/brainrotguard.git watch
cd watch

# Install dependencies
pip install -r requirements.txt

# Set up secrets and config
cp .env.example .env
# Edit .env: BRG_PIN, BRG_TIMEZONE, BRG_SIGNAL_URL, BRG_SIGNAL_ACCOUNT, BRG_SIGNAL_ADMIN

cp config.example.yaml config.yaml
# Edit config.yaml if you want to change defaults

# Run
export $(cat .env | xargs) && python main.py -c config.yaml
```

To keep it running in the background, use `screen`, `tmux`, or set up a systemd service.
