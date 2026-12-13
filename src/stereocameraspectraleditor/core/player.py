from threading import Event, Thread

import sounddevice as sd


class Player:
    def __init__(self, output=sd.OutputStream):
        self.output = output
        self.thread = None
        self.cancel = Event()
        self.position = 0
        self.error = None
        self.active = None

    def stop(self):
        self.cancel.set()
        if self.thread:
            self.thread.join()
        self.active = None

    def start(self, s, a, b, mode, params):
        self.stop()
        self.cancel.clear()
        self.position = a
        self.active = s.id
        self.error = None
        self.thread = Thread(target=self.run, args=(s, b, mode, params), daemon=True)
        self.thread.start()

    def run(self, s, b, mode, params):
        try:
            # Blocking PortAudio writes on a worker keep DSP out of callbacks.
            with self.output(
                samplerate=s.meta.rate, channels=2, dtype="float32", latency="low"
            ) as stream:
                while self.position < b and not self.cancel.is_set():
                    selection = s.selection
                    end = min(b, (self.position // s.size + 1) * s.size)
                    x = next(s.blocks(self.position, end, mode, params, selection))
                    for i in range(0, len(x), 256):
                        if self.cancel.is_set():
                            return
                        if (
                            i
                            and selection != s.selection
                            and mode
                            in (
                                "solo",
                                "inverse",
                                "preview",
                            )
                        ):
                            break
                        block = x[i : i + 256].copy(order="C")
                        stream.write(block)
                        self.position += len(block)
        except (sd.PortAudioError, RuntimeError, ValueError, OSError) as exc:
            self.error = exc
        finally:
            self.active = None
