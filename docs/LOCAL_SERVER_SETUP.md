# Local Minecraft Java Server Setup

**Purpose:** Run a private local Minecraft Java Edition server for the MinecraftAI agent.  
**Pinned version:** 1.21.11  
**Server type:** Official vanilla server JAR from Mojang  
**Status:** Instructions prepared; installation and first launch must be verified locally.

## Why 1.21.11?

MinecraftAI currently pins Mineflayer 4.39.0 and selected Minecraft Java 1.21.11 as the first compatibility target. Do not silently switch to another server version: a protocol mismatch can prevent the bot from joining.

Official release information: https://feedback.minecraft.net/hc/en-us/articles/41809981427213-Minecraft-Java-Edition-1-21-11-Mounts-of-Mayhem

Official Java server information and setup guidance: https://www.minecraft.net/en-us/download/server

## 1. Use a separate server directory

Keep server software and generated world files outside the Git repository.

Open PowerShell:

```powershell
$serverDir = Join-Path $HOME "Documents\MinecraftAI-Server-1.21.11"
New-Item -ItemType Directory -Force -Path $serverDir | Out-Null
Set-Location $serverDir
```

## 2. Download and verify the official server JAR

The URL below points to Mojang's content-addressed server artifact for 1.21.11:

`https://piston-data.mojang.com/v1/objects/64bb6d763bed0a9f1d632ec347938594144943ed/server.jar`

Download and verify it:

```powershell
$serverUrl = "https://piston-data.mojang.com/v1/objects/64bb6d763bed0a9f1d632ec347938594144943ed/server.jar"
Invoke-WebRequest -Uri $serverUrl -OutFile ".\server.jar"

$expectedSha256 = "f83b8e093865806f931c7e34aae41b177d4c076335263dd124c75d6d65dd1726"
$actualSha256 = (Get-FileHash ".\server.jar" -Algorithm SHA256).Hash.ToLowerInvariant()

if ($actualSha256 -ne $expectedSha256) {
    Remove-Item ".\server.jar" -ErrorAction SilentlyContinue
    throw "Server JAR checksum mismatch. The downloaded file was removed."
}

Write-Host "Verified Minecraft Java server 1.21.11"
Write-Host "SHA-256: $actualSha256"
```

Expected SHA-256:
`f83b8e093865806f931c7e34aae41b177d4c076335263dd124c75d6d65dd1726`

Do not continue if the checksum does not match.

## 3. First launch and EULA

Run the JAR once so it can create its initial files:

```powershell
java -Xms1G -Xmx2G -jar .\server.jar nogui
```

On first launch, the server normally stops until its EULA is accepted. Read the EULA file it creates. Only if the user agrees to Mojang/Microsoft's Minecraft EULA, open `eula.txt` in Notepad and change `eula=false` to `eula=true`.

Do not automate or pre-check acceptance. The person running the server must make that decision.

## 4. Keep the test server local

After the first launch creates `server.properties`, edit it in Notepad:

```powershell
notepad .\server.properties
```

Keep online authentication enabled and bind only to the local computer. Set or confirm these properties (edit the existing entries rather than adding duplicate keys):

```properties
server-ip=127.0.0.1
server-port=25565
online-mode=true
max-players=2
view-distance=6
simulation-distance=4
```

Do not configure router port forwarding. This project only needs local connections from the same PC.

## 5. Start the server

```powershell
java -Xms1G -Xmx2G -jar .\server.jar nogui
```

Wait for the server console to report that it is ready. Keep this PowerShell window open while the server is running.

To shut it down cleanly, enter:

```text
stop
```

Do not close the window abruptly while the world is saving.

## 6. Verify with the Minecraft Java client

1. Open Minecraft Launcher.
2. Create or select a Java Edition installation for version 1.21.11.
3. Launch the game and choose Multiplayer → Direct Connection.
4. Enter `localhost:25565`.
5. Join, verify the world loads, then disconnect and close the game.

The server's `online-mode=true` setting is intentional. Do not switch it off to bypass account authentication.

The same Microsoft account should not be used simultaneously by the normal client and the Mineflayer bot. After manually verifying the server, close the game client before the Mineflayer authentication test. We can use a viewer to observe the bot.

## Current observed status (2026-12-08)

The user downloaded the official 1.21.11 server JAR and the SHA-256 matched the expected value. The user then accepted the EULA and the server completed initial startup, reporting Survival as the default game mode, preparing the `world` level, and reaching `Done (1.860s)!`.

**Initial startup:** The first server start reported a wildcard bind (`*:25565`). The user replaced the full `server.properties` with a cleaned configuration, including `server-ip=127.0.0.1`, `online-mode=true`, `max-players=2`, `view-distance=6`, and `simulation-distance=4`. The next startup confirmed `Starting Minecraft server on 127.0.0.1:25565`, prepared the `world`, and reached `Done (0.626s)!`. It later logged `Server empty for 60 seconds, pausing`, consistent with `pause-when-empty-seconds=60`; this is not a startup failure. The server is ready for a Java-client join test.

## Phase 0 / Phase 1 verification record

- [x] Server JAR downloaded from Mojang CDN.
- [x] SHA-256 verified.
- [x] EULA accepted by the user; server successfully completed first startup.
- [ ] Local-only bind confirmed (`127.0.0.1`).
- [ ] Online authentication confirmed (`online-mode=true`).
- [x] Server starts and reaches ready state (initial startup tested; repeat after local-only configuration).
- [ ] Java client can join `localhost:25565`.
- [ ] Clean shutdown preserves the world.

Never commit server JARs, world saves, EULA acceptance files, server logs, or account tokens to Git.
