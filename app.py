"""Start the Blob Grid webcam-to-MIDI controller."""
import sys

from tracker_csrt import main


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError, ValueError) as error:
        print(f'Blob Grid stopped: {error}', file=sys.stderr)
        raise SystemExit(1)
