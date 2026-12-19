"""Headless checks for amix graph construction; no Qt or mpv required."""
from player.mixer import build_lavfi_filter
from player.tracks import AudioTrack

tracks = [
    AudioTrack(id=1, volume=100),
    AudioTrack(id=2, volume=80),
    AudioTrack(id=3, volume=100, muted=True),
]
graph = build_lavfi_filter(tracks)
assert graph == (
    "[aid1]volume=1.0[a1];[aid2]volume=0.8[a2];"
    "[a1][a2]amix=inputs=2:duration=longest[ao]"
), graph
assert "[aid1]" in graph and "[aid2]" in graph
assert "[aid3]" not in graph and "volume=0.8" in graph and "amix=inputs=2" in graph
print("3-track (one muted):", graph)

single = build_lavfi_filter([AudioTrack(id=7, volume=80)])
assert single == "[aid7]volume=0.8[a1];[a1]anull[ao]", single
assert "amix=" not in single
print("single track:", single)

assert build_lavfi_filter([]) == ""
assert build_lavfi_filter([AudioTrack(id=5, muted=True)]) == ""
print("zero tracks: empty filter (fallback audio)")
print("all muted: empty filter (explicit silence handled by mixer)")
print("PASS: all headless mixer filter tests")
