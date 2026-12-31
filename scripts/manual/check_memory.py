
from memory import (
    save_memory,
    search_memory,
    list_memories,
    delete_memory
)

USER_ID = "default"


print("\nSAVING MEMORIES")

print(save_memory(
    USER_ID,
    "project",
    "My final-year project is Packet Sniffing with Anomaly Detection."
))

print(save_memory(
    USER_ID,
    "skills",
    "I use Python for programming."
))

print(save_memory(
    USER_ID,
    "study",
    "My daily study time is 4 hours."
))


print("\nSEARCHING MEMORIES")

print(search_memory(USER_ID, "project"))


print("\nALL MEMORIES")

print(list_memories(USER_ID))