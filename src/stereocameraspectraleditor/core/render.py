import soundfile as sf


def render(session, path):
    with (
        open(path, "xb") as target,
        sf.SoundFile(
            target,
            "w",
            samplerate=session.meta.rate,
            channels=2,
            format="WAV",
            subtype="FLOAT",
        ) as output,
    ):
        for block in session.blocks(0, session.meta.frames, "edited", ()):
            output.write(block)
