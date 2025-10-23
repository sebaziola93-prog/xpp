# --- START OF FILE music_cog(2).py (poprawiony) ---
import discord
from discord.ext import commands
from discord import app_commands
import yt_dlp
import asyncio
import traceback
import os
# NOWY IMPORT
from concurrent.futures import ProcessPoolExecutor
from typing import Union # Potrzebne, jeśli używasz Python < 3.10 dla type hints z |

# ----------- WAŻNE: SKONFIGURUJ TĘ ŚCIEŻKĘ -----------
FFMPEG_CUSTOM_PATH = None #
# Opcje dla yt-dlp
YDL_OPTS_DEFAULT = {
    'format': 'bestaudio[acodec=opus][protocol^=http]/bestaudio[ext=opus][protocol^=http]/bestaudio[ext=m4a][protocol^=http]/bestaudio[ext=aac][protocol^=http]/bestaudio[protocol^=http]/best[protocol^=http]',
    'noplaylist': True,
    'quiet': True,
    'no_warnings': True,
    'extract_flat': 'discard_inarchive',
    'default_search': 'ytsearch1:',
    'source_address': '0.0.0.0',
    'keepvideo': False,
    'prefer_ffmpeg': True,
    'skip_download': True,
    'forcejson': True,
    'ignoreerrors': True,
    'socket_timeout': 15,
    'cachedir': False,
}

# Opcje dla FFmpeg
FFMPEG_OPTS_DEFAULT = {
    'before_options': '-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 -icy 0',
    'options': '-vn -loglevel error -ar 48000 -ac 2'
}

# --- Helper function for ytdl in process ---
def _extract_info_sync_process(query: str, ydl_opts: dict):
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(query, download=False)
    except Exception as e:
        return {'_type': 'error', 'error_msg': str(e), 'error_type': type(e).__name__}

# --- Player Controls View ---
class PlayerControlsView(discord.ui.View):
    def __init__(self, music_cog: 'Music', interaction_guild_id: int, original_interaction_user_id: int):
        super().__init__(timeout=None) # Persistent view
        self.music_cog = music_cog
        self.guild_id = interaction_guild_id
        self.original_interaction_user_id = original_interaction_user_id

    async def _check_user_permission(self, interaction: discord.Interaction) -> bool:
        state = self.music_cog._get_guild_state(interaction.guild_id)
        vc = state.get("voice_client")

        if not interaction.user.voice or not interaction.user.voice.channel:
            await interaction.response.send_message("🚫 Musisz być na kanale głosowym, aby użyć tych kontrolek.", ephemeral=True)
            return False
        if vc and vc.is_connected() and interaction.user.voice.channel != vc.channel:
            await interaction.response.send_message("🚫 Musisz być na tym samym kanale głosowym co ja, aby użyć tych kontrolek.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Pomiń", style=discord.ButtonStyle.primary, emoji="⏭️", custom_id="music_skip_button")
    async def skip_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True, thinking=False)

        if not await self._check_user_permission(interaction):
            return

        state = self.music_cog._get_guild_state(self.guild_id)
        if not state["voice_client"] or not state["voice_client"].is_connected():
            await interaction.followup.send("🚫 Nie jestem na kanale głosowym.", ephemeral=True); return
        if not state["is_playing"] or not state["current_song_info"]:
            await interaction.followup.send("🚫 Nic aktualnie nie gram, abym mógł pominąć.", ephemeral=True); return

        skipped_title = state["current_song_info"]["title"]
        
        if state["voice_client"].is_playing() or state["voice_client"].is_paused():
            state["voice_client"].stop()
            if state.get("text_channel"):
                try:
                    embed = self.music_cog._create_embed(
                        interaction=interaction,
                        title="⏭️ Pominięto Utwór",
                        description=f"`{skipped_title}` został pominięty przez {interaction.user.mention}.",
                        color=discord.Color.green()
                    )
                    await state["text_channel"].send(embed=embed, delete_after=30)
                except discord.HTTPException: pass
            await interaction.followup.send("✅ Pomyślnie zagłosowano za pominięciem.", ephemeral=True)
        else:
            self.music_cog.bot.loop.create_task(self.music_cog._play_song_from_queue(self.guild_id))
            await interaction.followup.send("✅ Utwór zostanie pominięty (stan nietypowy).", ephemeral=True)


    @discord.ui.button(label="Zatrzymaj", style=discord.ButtonStyle.danger, emoji="⏹️", custom_id="music_stop_button")
    async def stop_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True, thinking=False)

        if not await self._check_user_permission(interaction):
            return

        state = self.music_cog._get_guild_state(self.guild_id)
        if not state["voice_client"] or not (state["is_playing"] or state["queue"] or state["current_song_info"]):
            await interaction.followup.send("🚫 Nic nie gram, ani nie ma nic w kolejce, abym mógł zatrzymać.", ephemeral=True); return
        
        original_now_playing_message = state.get("now_playing_message")
        await self.music_cog._cleanup_guild_state(self.guild_id)

        if state.get("text_channel"):
            embed = self.music_cog._create_embed(
                interaction=interaction,
                title="⏹️ Muzyka Zatrzymana",
                description=f"Odtwarzanie zostało zatrzymane i kolejka wyczyszczona przez {interaction.user.mention}.",
                color=discord.Color.orange()
            )
            try:
                await state["text_channel"].send(embed=embed, delete_after=60)
                if original_now_playing_message and isinstance(original_now_playing_message, discord.Message):
                    try:
                        view = discord.ui.View.from_message(original_now_playing_message)
                        if view:
                            for item in view.children:
                                if isinstance(item, discord.ui.Button): item.disabled = True
                            await original_now_playing_message.edit(view=view)
                    except discord.HTTPException: pass
            except discord.HTTPException: pass
        await interaction.followup.send("✅ Odtwarzanie zatrzymane.", ephemeral=True)

    async def on_timeout(self):
        state = self.music_cog._get_guild_state(self.guild_id)
        message = state.get("now_playing_message")
        if message and isinstance(message, discord.Message):
            try:
                await message.edit(view=None)
            except discord.HTTPException:
                pass
        state["now_playing_message_view"] = None


class Music(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.guild_states = {}
        self.ffmpeg_path = self._determine_ffmpeg_path()
        if self.ffmpeg_path == "ffmpeg" and FFMPEG_CUSTOM_PATH and not os.path.exists(FFMPEG_CUSTOM_PATH):
             print(f"[MusicCog][WARN] FFMPEG_CUSTOM_PATH ('{FFMPEG_CUSTOM_PATH}') nie istnieje. Używam 'ffmpeg' z PATH.")
        elif self.ffmpeg_path != "ffmpeg":
             print(f"[MusicCog][INFO] Używam FFmpeg z niestandardowej ścieżki: {self.ffmpeg_path}")
        else:
             print(f"[MusicCog][INFO] Używam FFmpeg znalezionego w systemowym PATH.")

        num_workers = min(2, (os.cpu_count() or 1))
        print(f"[MusicCog][INFO] Próba utworzenia ProcessPoolExecutor z {num_workers} workerami.")
        try:
            self.process_executor = ProcessPoolExecutor(max_workers=num_workers)
            print(f"[MusicCog][INFO] Pomyślnie utworzono ProcessPoolExecutor.")
        except NotImplementedError: 
            self.process_executor = None
            print("[MusicCog][WARN] ProcessPoolExecutor nie jest wspierany na tej platformie. Używam domyślnego ThreadPoolExecutor.")
        except Exception as e:
            self.process_executor = None
            print(f"[MusicCog][ERROR] Nie udało się utworzyć ProcessPoolExecutor: {e}. Używam domyślnego ThreadPoolExecutor.")

    def _determine_ffmpeg_path(self) -> str:
        if FFMPEG_CUSTOM_PATH and os.path.exists(FFMPEG_CUSTOM_PATH):
            return FFMPEG_CUSTOM_PATH
        return "ffmpeg"

    # ZMODYFIKOWANA LINIA:
    def _create_embed(self, interaction: discord.Interaction | None, title: str, description: str | None = None, color: discord.Color = discord.Color.blurple(), fields: list[tuple[str, str, bool]] | None = None) -> discord.Embed:
        embed = discord.Embed(title=title, description=description, color=color) # description=None jest OK dla Embed
        if self.bot.user and self.bot.user.avatar:
            footer_text = f"{self.bot.user.name} Music"
            if interaction and hasattr(interaction, 'user'): # Interaction can sometimes be None or a different type not having 'user' directly
                # Check if interaction is app_commands.ContextMenu or similar lacking a 'user' attribute but having 'target_user' or equivalent
                user_obj = interaction.user if hasattr(interaction, 'user') else None
                if user_obj : # Ensure user_obj is a valid user-like object
                     footer_text += f" | Zażądane przez: {user_obj.display_name}"
            embed.set_footer(text=footer_text, icon_url=self.bot.user.avatar.url)
        elif self.bot.user: # Case where avatar might be None but user exists
             embed.set_footer(text=f"{self.bot.user.name} Music")
        else: # Fallback if self.bot.user is somehow None
             embed.set_footer(text="Bot Music")
        
        if fields:
            for name, value, inline in fields:
                embed.add_field(name=name, value=value, inline=inline)
        return embed

    def _get_guild_state(self, guild_id: int) -> dict:
        if guild_id not in self.guild_states:
            self.guild_states[guild_id] = {
                "queue": [], "voice_client": None, "is_playing": False,
                "current_song_info": None, "text_channel": None,
                "current_ffmpeg_source": None,
                "now_playing_message": None,
                "now_playing_message_view": None,
            }
        return self.guild_states[guild_id]

    def _try_cleanup_source(self, source_to_cleanup, guild_id_for_log="N/A"):
        if source_to_cleanup and hasattr(source_to_cleanup, 'cleanup') and callable(source_to_cleanup.cleanup):
            try: source_to_cleanup.cleanup()
            except Exception as e: print(f"[MusicCog][CleanupError] Błąd podczas cleanup dla źródła w gildii {guild_id_for_log}: {e}")

    async def _cleanup_guild_state(self, guild_id: int):
        state = self._get_guild_state(guild_id)
        
        now_playing_msg = state.get("now_playing_message")
        if now_playing_msg and isinstance(now_playing_msg, discord.Message):
            try:
                embed = self._create_embed(
                    interaction=None, 
                    title="⏹️ Odtwarzanie Zakończone",
                    description="Bot opuścił kanał, a kolejka została wyczyszczona.",
                    color=discord.Color.dark_grey()
                )
                await now_playing_msg.edit(embed=embed, view=None) 
            except (discord.NotFound, discord.HTTPException):
                pass 
        state["now_playing_message"] = None
        if state.get("now_playing_message_view"):
            try: state["now_playing_message_view"].stop() 
            except: pass
        state["now_playing_message_view"] = None

        source_to_clear = state.get("current_ffmpeg_source")
        if source_to_clear:
            self._try_cleanup_source(source_to_clear, guild_id)
        state["current_ffmpeg_source"] = None

        if state["voice_client"]:
            vc = state["voice_client"]
            if vc.is_playing() or vc.is_paused(): vc.stop()
            if vc.is_connected(): await vc.disconnect(force=False)
        state["voice_client"] = None
        
        text_channel_preserved = state.get("text_channel")
        self.guild_states[guild_id] = {
            "queue": [], "voice_client": None, "is_playing": False,
            "current_song_info": None, "text_channel": text_channel_preserved, 
            "current_ffmpeg_source": None, "now_playing_message": None,
            "now_playing_message_view": None
        }


    async def _play_song_from_queue(self, guild_id: int):
        state = self._get_guild_state(guild_id)
        previous_source = state.get("current_ffmpeg_source")
        if previous_source:
            self._try_cleanup_source(previous_source, guild_id)
        state["current_ffmpeg_source"] = None
        
        old_np_msg = state.get("now_playing_message")
        # No specific action on old_np_msg here as a new one will be sent or handled by empty queue.
        state["now_playing_message"] = None # Reset for new song or empty queue message
        if state.get("now_playing_message_view"):
            try: state["now_playing_message_view"].stop()
            except: pass
        state["now_playing_message_view"] = None


        if not state["queue"] or state["is_playing"]: return
        if not state["voice_client"] or not state["voice_client"].is_connected():
            if state["queue"]:
                 print(f"[MusicCog][PlayQueueError] Klient głosowy nieaktywny, ale kolejka niepusta ({len(state['queue'])} utworów) w gildii {guild_id}. Czyszczę kolejkę.")
                 state["queue"].clear()
                 state["is_playing"] = False 
                 state["current_song_info"] = None
                 if state.get("text_channel"):
                     await self._handle_empty_queue_message(state, guild_id, "Klient głosowy nieaktywny, kolejka wyczyszczona.")
            return

        state["is_playing"] = True
        song_data = state["queue"].pop(0)
        state["current_song_info"] = song_data

        ffmpeg_source_obj = None
        try:
            ffmpeg_source_obj = discord.FFmpegPCMAudio(
                song_data['stream_url'], executable=self.ffmpeg_path, **FFMPEG_OPTS_DEFAULT
            )
            state["current_ffmpeg_source"] = ffmpeg_source_obj
            transformed_source = discord.PCMVolumeTransformer(ffmpeg_source_obj)
        except discord.ClientException as e:
            print(f"[MusicCog][Error] ClientException podczas tworzenia źródła audio dla '{song_data['title']}' w gildii {guild_id}: {e}")
            if state["text_channel"]:
                err_embed = self._create_embed(song_data.get('requester_interaction'), "⚠️ Błąd FFmpeg", f"Podczas przygotowania `{song_data['title']}`: `{e}`. Pomijam utwór.", discord.Color.red())
                try: await state["text_channel"].send(embed=err_embed, delete_after=30)
                except discord.HTTPException: pass
            if ffmpeg_source_obj: self._try_cleanup_source(ffmpeg_source_obj, guild_id)
            state["current_ffmpeg_source"] = None; state["is_playing"] = False; state["current_song_info"] = None
            self.bot.loop.create_task(self._play_song_from_queue(guild_id))
            return
        except Exception as e:
            print(f"[MusicCog][Error] Nieoczekiwany błąd ({type(e).__name__}) tworzenia źródła audio dla '{song_data['title']}' w gildii {guild_id}: {e}")
            traceback.print_exc()
            if state["text_channel"]:
                err_embed = self._create_embed(song_data.get('requester_interaction'), "🔥 Krytyczny Błąd Przygotowania Utworu", f"Wystąpił błąd dla `{song_data['title']}`: `{type(e).__name__}`. Pomijam.", discord.Color.dark_red())
                try: await state["text_channel"].send(embed=err_embed, delete_after=30)
                except discord.HTTPException: pass
            if ffmpeg_source_obj: self._try_cleanup_source(ffmpeg_source_obj, guild_id)
            state["current_ffmpeg_source"] = None; state["is_playing"] = False; state["current_song_info"] = None
            self.bot.loop.create_task(self._play_song_from_queue(guild_id))
            return

        def after_playing_callback(error):
            current_callback_state = self._get_guild_state(guild_id) 
            if error: print(f"[MusicCog][CallbackError] Błąd odtwarzacza w gildii {guild_id}: {error}")

            source_that_finished = current_callback_state.get("current_ffmpeg_source")
            if source_that_finished:
                self._try_cleanup_source(source_that_finished, guild_id)
            current_callback_state["current_ffmpeg_source"] = None
            
            current_callback_state["is_playing"] = False
            finished_song_info = current_callback_state.get("current_song_info", {})
            finished_song_title = finished_song_info.get("title", "Nieznany utwór")
            current_callback_state["current_song_info"] = None

            if not current_callback_state["queue"] and current_callback_state.get("text_channel"):
                self.bot.loop.create_task(
                    self._handle_empty_queue_message(current_callback_state, guild_id, finished_song_title, song_ended=True)
                )
            
            self.bot.loop.create_task(self._play_song_from_queue(guild_id))

        try:
            if state["voice_client"] and state["voice_client"].is_connected():
                 state["voice_client"].play(transformed_source, after=after_playing_callback)
            else:
                 after_playing_callback(RuntimeError("VoiceClient disconnected before play could start"))
                 return
        except discord.ClientException as e:
            print(f"[MusicCog][PlayClientError] Błąd ClientException podczas state.voice_client.play() w gildii {guild_id}: {e}")
            after_playing_callback(e)
            return
        except Exception as e:
            print(f"[MusicCog][PlayGenericError] Błąd Exception podczas state.voice_client.play() w gildii {guild_id}: {e}")
            traceback.print_exc()
            after_playing_callback(e)
            return
        
        if state["text_channel"]:
            requester = song_data.get('requester')
            original_interaction_for_embed = song_data.get('requester_interaction')
            
            # If requester_interaction is not available, try to use a "dummy" interaction from requester
            if not original_interaction_for_embed and requester:
                 pass # interaction will be None if not from song_data

            embed_fields = []
            if song_data.get('duration_str'):
                embed_fields.append(("Czas", song_data['duration_str'], True))
            if requester: # User object
                embed_fields.append(("Zażądane przez", requester.mention, True))

            embed = self._create_embed(
                interaction=original_interaction_for_embed, 
                title="🎵 Teraz Odtwarzane",
                description=f"[{song_data['title']}]({song_data['webpage_url']})",
                color=discord.Color.blue(),
                fields=embed_fields
            )
            if song_data.get('thumbnail'): embed.set_thumbnail(url=song_data['thumbnail'])
            
            view = PlayerControlsView(music_cog=self, interaction_guild_id=guild_id, original_interaction_user_id=requester.id if requester else 0) # Fallback for ID
            try:
                if state.get("now_playing_message") and isinstance(state["now_playing_message"], discord.Message):
                    try: await state["now_playing_message"].delete()
                    except: pass 
                
                now_playing_msg_obj = await state["text_channel"].send(embed=embed, view=view)
                state["now_playing_message"] = now_playing_msg_obj
                state["now_playing_message_view"] = view
            except discord.HTTPException as e:
                print(f"[MusicCog][EmbedSendError] Błąd wysyłania embeda 'Teraz Odtwarzane' w gildii {guild_id}: {e}")

    async def _handle_empty_queue_message(self, state: dict, guild_id: int, ended_song_title: str | None = None, song_ended: bool = False):
        if not state.get("text_channel"): return

        now_playing_msg = state.get("now_playing_message")
        desc_message = "Kolejka jest teraz pusta."
        if song_ended and ended_song_title:
            desc_message = f"Zakończono: `{ended_song_title}`. Kolejka jest teraz pusta."

        empty_embed = self._create_embed(
            interaction=None,
            title="✅ Kolejka Pusta",
            description=desc_message,
            color=discord.Color.light_grey()
        )
        
        if now_playing_msg and isinstance(now_playing_msg, discord.Message):
            try:
                await now_playing_msg.edit(embed=empty_embed, view=None, delete_after=60) 
                state["now_playing_message"] = None 
                if state.get("now_playing_message_view"):
                    state["now_playing_message_view"].stop()
                state["now_playing_message_view"] = None
                return 
            except (discord.NotFound, discord.HTTPException): 
                pass 

        try: 
            await state["text_channel"].send(embed=empty_embed, delete_after=60)
        except discord.HTTPException as e:
            print(f"[MusicCog][CallbackMessageError] Błąd wysyłania wiad. o pustej kolejce w gildii {guild_id}: {e}")


    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        if not member.guild: return
        state = self._get_guild_state(member.guild.id)
        vc = state.get("voice_client")

        if not vc or not vc.is_connected(): return

        if member.id == self.bot.user.id and before.channel and not after.channel:
            await self._cleanup_guild_state(member.guild.id)
            return
        
        if vc.channel:
            human_members = [m for m in vc.channel.members if not m.bot]
            if not human_members:
                if state["text_channel"]:
                    info_embed = self._create_embed(None, "👋 Samotny Bot", f"Wygląda na to, że jestem sama na kanale ({vc.channel.mention}), więc opuszczę go za chwilę.", discord.Color.gold())
                    try: await state["text_channel"].send(embed=info_embed, delete_after=45)
                    except discord.HTTPException: pass
                
                await asyncio.sleep(30)

                current_vc_after_delay = self._get_guild_state(member.guild.id).get("voice_client")
                if current_vc_after_delay and current_vc_after_delay.is_connected() and current_vc_after_delay.channel:
                    human_members_after_delay = [m for m in current_vc_after_delay.channel.members if not m.bot]
                    if not human_members_after_delay:
                        await self._cleanup_guild_state(member.guild.id)


    @app_commands.command(name="leave", description="Bot opuszcza kanał głosowy i czyści kolejkę.")
    @app_commands.guild_only()
    async def leave_cmd(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        state = self._get_guild_state(interaction.guild_id)
        if not state["voice_client"] or not state["voice_client"].is_connected():
            embed = self._create_embed(interaction, "🤷‍♀️ Nic Do Zrobienia", "Nie jestem aktualnie na żadnym kanale głosowym.", discord.Color.orange())
            await interaction.followup.send(embed=embed, ephemeral=True); return
        
        await self._cleanup_guild_state(interaction.guild_id)
        embed = self._create_embed(interaction, "✅ Opuściłem Kanał", "Opuściłam kanał głosowy i wyczyściłam kolejkę.", discord.Color.green())
        await interaction.followup.send(embed=embed, ephemeral=True)

    def _format_duration(self, duration_seconds: int | None) -> str:
        if duration_seconds is None: return "N/A"
        try: duration_seconds = int(duration_seconds)
        except (ValueError, TypeError): return "N/A"
        if duration_seconds <= 0: return "N/A"
        h, rem = divmod(duration_seconds, 3600); m, s = divmod(rem, 60)
        return f"{h:d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"

    @app_commands.command(name="play", description="Odtwarza piosenkę (URL YouTube/SoundCloud lub fraza).")
    @app_commands.describe(query="URL (YouTube, Spotify, SoundCloud itp.) lub fraza do wyszukania na YouTube.")
    @app_commands.guild_only()
    async def play_cmd(self, interaction: discord.Interaction, query: str):
        await interaction.response.defer(thinking=True)
        state = self._get_guild_state(interaction.guild_id)

        if not interaction.user.voice or not interaction.user.voice.channel:
            embed = self._create_embed(interaction, "🚫 Wymagany Kanał Głosowy", "Musisz być na kanale głosowym, aby użyć tej komendy.", discord.Color.red())
            await interaction.edit_original_response(embed=embed); return

        user_voice_channel = interaction.user.voice.channel
        current_vc = state.get("voice_client")

        if not current_vc or not current_vc.is_connected():
            try:
                state["voice_client"] = await user_voice_channel.connect(timeout=15.0, reconnect=True)
            except Exception as e:
                err_desc = f"Nie mogłem dołączyć do Twojego kanału ({user_voice_channel.mention}): `{e}`"
                if isinstance(e, asyncio.TimeoutError): err_desc = f"Przekroczono czas oczekiwania na połączenie z kanałem {user_voice_channel.mention}."
                embed = self._create_embed(interaction, "⚠️ Błąd Połączenia", err_desc, discord.Color.red())
                await interaction.edit_original_response(embed=embed); return
        elif current_vc.channel != user_voice_channel:
            try:
                await current_vc.move_to(user_voice_channel)
            except Exception as e:
                err_desc = f"Nie mogłem przenieść się na Twój kanał ({user_voice_channel.mention}): `{e}`"
                if isinstance(e, asyncio.TimeoutError): err_desc = f"Przekroczono czas oczekiwania na przeniesienie na kanał {user_voice_channel.mention}."
                embed = self._create_embed(interaction, "⚠️ Błąd Przenoszenia", err_desc, discord.Color.red())
                await interaction.edit_original_response(embed=embed); return
        
        state["text_channel"] = interaction.channel
        ydl_opts_specific = YDL_OPTS_DEFAULT.copy()
        
        search_embed = self._create_embed(interaction, "🔍 Wyszukiwanie...", f"Szukam informacji o `{query[:100]}{'...' if len(query)>100 else ''}`", discord.Color.gold())
        await interaction.edit_original_response(embed=search_embed)
        
        songs_to_add = []
        extracted_info = None
        try:
            loop = asyncio.get_event_loop()
            if self.process_executor:
                extracted_info = await loop.run_in_executor(self.process_executor, _extract_info_sync_process, query, ydl_opts_specific)
                if isinstance(extracted_info, dict) and extracted_info.get('_type') == 'error':
                    raise yt_dlp.utils.DownloadError(f"Błąd w procesie potomnym ({extracted_info.get('error_type', 'UnknownError')}): {extracted_info.get('error_msg', 'N/A')}")
            else:
                def ydl_sync_call_in_thread(q, opts):
                    with yt_dlp.YoutubeDL(opts) as ydl: return ydl.extract_info(q, download=False)
                extracted_info = await loop.run_in_executor(None, ydl_sync_call_in_thread, query, ydl_opts_specific)

            if not extracted_info:
                err_embed = self._create_embed(interaction, "🙁 Brak Wyników", f"Nie znaleziono żadnych wyników dla: `{query}`.", discord.Color.orange())
                await interaction.edit_original_response(embed=err_embed); return

            entry_to_process = None; playlist_title_for_message = None
            if '_type' in extracted_info and extracted_info['_type'] == 'playlist':
                if extracted_info.get('entries') and len(extracted_info['entries']) > 0:
                    entry_to_process = extracted_info['entries'][0] 
                    playlist_title_for_message = extracted_info.get('title', query) 
                else:
                    err_embed = self._create_embed(interaction, " Playlist Pusta", f"Playlista `{extracted_info.get('title', query)}` jest pusta lub nie udało się jej załadować.", discord.Color.orange())
                    await interaction.edit_original_response(embed=err_embed); return
            else: entry_to_process = extracted_info

            if not entry_to_process:
                err_embed = self._create_embed(interaction, "🤔 Problem z Danymi", f"Nie udało się uzyskać danych utworu dla `{query}`.", discord.Color.orange())
                await interaction.edit_original_response(embed=err_embed); return
            
            if entry_to_process.get('_type') == 'unavailable' or entry_to_process.get('extractor_key') == 'Generic':
                 err_embed = self._create_embed(interaction, "🚫 Utwór Niedostępny", f"Utwór `{entry_to_process.get('title', query)}` jest niedostępny lub wystąpił błąd ekstrakcji.", discord.Color.red())
                 await interaction.edit_original_response(embed=err_embed); return

            url_for_ffmpeg = entry_to_process.get('url') 
            if not url_for_ffmpeg: 
                if entry_to_process.get('webpage_url'): url_for_ffmpeg = entry_to_process.get('webpage_url')
                else:
                    err_embed = self._create_embed(interaction, "🚫 Brak Linku", f"Nie udało się uzyskać bezpośredniego linku do strumienia ani strony dla `{entry_to_process.get('title', query)}`.", discord.Color.red())
                    await interaction.edit_original_response(embed=err_embed); return

            title = entry_to_process.get('title', 'Nieznany Tytuł')
            if title == '[Deleted video]' or title == '[Private video]':
                err_embed = self._create_embed(interaction, "🚫 Utwór Usunięty/Prywatny", f"Utwór `{query}` (lub pierwszy z playlisty) jest usunięty lub prywatny.", discord.Color.red())
                await interaction.edit_original_response(embed=err_embed); return

            songs_to_add.append({
                'title': title, 'stream_url': url_for_ffmpeg, 
                'webpage_url': entry_to_process.get('webpage_url', query), 
                'thumbnail': entry_to_process.get('thumbnail'),
                'duration_str': self._format_duration(entry_to_process.get('duration')), 
                'requester': interaction.user, 
                'requester_interaction': interaction 
            })
            
            desc_added = f"[{songs_to_add[0]['title']}]({songs_to_add[0]['webpage_url']})"
            if playlist_title_for_message: desc_added += f"\n(z playlisty `{playlist_title_for_message}`)"
            
            if not state["queue"] and not state["is_playing"]:
                 desc_added += f"\n\n▶️ Rozpoczynam odtwarzanie..."
            
            add_embed = self._create_embed(interaction, "✅ Dodano do Kolejki", desc_added, discord.Color.green())
            if songs_to_add[0].get('thumbnail'): add_embed.set_thumbnail(url=songs_to_add[0]['thumbnail'])
            await interaction.edit_original_response(embed=add_embed)

        except yt_dlp.utils.DownloadError as e:
            error_message_clean = str(e);
            if "ERROR:" in error_message_clean: error_message_clean = error_message_clean.split("ERROR:", 1)[1].strip()
            err_embed = self._create_embed(interaction, "⚠️ Błąd Pobierania Danych", f"`{error_message_clean[:1500]}`", discord.Color.red())
            await interaction.edit_original_response(embed=err_embed); return
        except Exception as e:
            print(f"[MusicCog][PlayCmd_Error] Nieoczekiwany błąd w play_cmd dla '{query}': {type(e).__name__} - {e}"); traceback.print_exc()
            err_embed = self._create_embed(interaction, "💥 Błąd Serwera", f"Wystąpił nieoczekiwany błąd: `{type(e).__name__}`.", discord.Color.dark_red())
            await interaction.edit_original_response(embed=err_embed); return

        if not songs_to_add:
             if not interaction.is_done(): # Check if response already sent
                err_embed = self._create_embed(interaction, "🤔 Coś Poszło Nie Tak", "Nie udało się dodać żadnych utworów.", discord.Color.orange())
                await interaction.edit_original_response(embed=err_embed)
             return

        for song_data in songs_to_add: state["queue"].append(song_data)
        if not state["is_playing"]:
            self.bot.loop.create_task(self._play_song_from_queue(interaction.guild_id))


    @app_commands.command(name="stop", description="Zatrzymuje muzykę, czyści kolejkę i opuszcza kanał.")
    @app_commands.guild_only()
    async def stop_cmd(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=False) 
        state = self._get_guild_state(interaction.guild_id)
        if not state["voice_client"] or not (state["is_playing"] or state["queue"] or state["current_song_info"]):
            embed = self._create_embed(interaction, "🚫 Nic Do Zatrzymania", "Nic nie gram, ani nie ma nic w kolejce.", discord.Color.orange())
            await interaction.followup.send(embed=embed, ephemeral=True); return
        
        await self._cleanup_guild_state(interaction.guild_id)
        embed = self._create_embed(interaction, "⏹️ Zatrzymano Muzykę", "Zatrzymano muzykę, wyczyszczono kolejkę i opuszczono kanał.", discord.Color.orange())
        await interaction.followup.send(embed=embed)


    @app_commands.command(name="skip", description="Pomija aktualnie odtwarzaną piosenkę.")
    @app_commands.guild_only()
    async def skip_cmd(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=False)
        state = self._get_guild_state(interaction.guild_id)
        if not state["voice_client"] or not state["voice_client"].is_connected():
            embed = self._create_embed(interaction, "🚫 Brak Połączenia", "Nie jestem na kanale głosowym.", discord.Color.orange())
            await interaction.followup.send(embed=embed, ephemeral=True); return
        if not state["is_playing"] or not state["current_song_info"]:
            embed = self._create_embed(interaction, "🚫 Nic Nie Gra", "Nic aktualnie nie gram, abym mógł pominąć.", discord.Color.orange())
            await interaction.followup.send(embed=embed, ephemeral=True); return

        skipped_title = state["current_song_info"]["title"]
        
        if state["voice_client"].is_playing() or state["voice_client"].is_paused():
            state["voice_client"].stop() 
        else: 
            source_to_clear = state.get("current_ffmpeg_source")
            if source_to_clear: self._try_cleanup_source(source_to_clear, interaction.guild_id)
            state["current_ffmpeg_source"] = None; state["is_playing"] = False; state["current_song_info"] = None
            self.bot.loop.create_task(self._play_song_from_queue(interaction.guild_id)) 
        
        embed = self._create_embed(interaction, "⏭️ Pominięto", f"Pominięto: `{skipped_title}`", discord.Color.green())
        await interaction.followup.send(embed=embed)

    # ---------- POCZĄTEK POPRAWIONEJ FUNKCJI ----------
    @app_commands.command(name="queue", description="Wyświetla aktualną kolejkę piosenek.")
    @app_commands.guild_only()
    async def queue_cmd(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        state = self._get_guild_state(interaction.guild_id)
        if not state["current_song_info"] and not state["queue"]:
            embed = self._create_embed(interaction, "🎶 Kolejka Muzyczna", "Kolejka jest pusta. Użyj `/play` aby dodać utwory!", discord.Color.purple())
            await interaction.followup.send(embed=embed, ephemeral=True); return

        embed = discord.Embed(title="🎶 Kolejka Muzyczna", color=discord.Color.purple())
        if interaction.guild and interaction.guild.icon: embed.set_thumbnail(url=interaction.guild.icon.url)

        if state["current_song_info"]:
            s = state["current_song_info"]
            requester = s.get('requester') 
            embed.add_field(
                name=f"▶️ Aktualnie odtwarzane ({s.get('duration_str', 'N/A')})",
                value=f"[{s['title']}]({s['webpage_url']})\n*Zażądane przez: {requester.mention if requester else 'Nieznany'}*",
                inline=False
            )

        if state["queue"]:
            queue_list_text = []
            max_display = 10 
            for i, s_data in enumerate(state["queue"][:max_display]):
                requester_q = s_data.get('requester')
                entry_text = f"`{i+1}.` [{s_data['title']}]({s_data['webpage_url']}) ({s_data.get('duration_str', 'N/A')})\n   *Zażądane przez: {requester_q.mention if requester_q else 'Nieznany'}*"
                
                # ZMIANA ZNAJDUJE SIĘ TUTAJ
                # Poprawne obliczanie długości na podstawie atrybutów .name i .value obiektu pola
                current_length = sum(len(field.name) + len(field.value) for field in embed.fields) if embed.fields else 0
                
                current_length += len(embed.title if embed.title else "") + len(embed.description if embed.description else "")
                current_length += sum(len(t) for t in queue_list_text) + len(entry_text)

                if current_length > 5500: # Discord embed limit is 6000 total characters
                    num_omitted = len(state["queue"]) - i
                    queue_list_text.append(f"... i {num_omitted} więcej utworów (limit wyświetlania).")
                    break
                queue_list_text.append(entry_text)
            
            if queue_list_text:
                embed.add_field(name="📜 Następne w kolejce:", value="\n\n".join(queue_list_text), inline=False)
        elif state["current_song_info"]:
             embed.add_field(name="📜 Następne w kolejce:", value="Kolejka jest pusta!", inline=False)
        
        footer_text_queue = f"Łącznie utworów w kolejce (oczekujących): {len(state['queue'])}"
        if self.bot.user: footer_text_queue += f" | {self.bot.user.name} Music"
        embed.set_footer(text=footer_text_queue, icon_url=self.bot.user.avatar.url if self.bot.user and self.bot.user.avatar else None)

        if not embed.fields: 
             fallback_embed = self._create_embed(interaction, "🎶 Kolejka Muzyczna", "Brak informacji do wyświetlenia.", discord.Color.purple())
             await interaction.followup.send(embed=fallback_embed, ephemeral=True); return
        
        try:
            await interaction.followup.send(embed=embed, ephemeral=True)
        except discord.HTTPException:
            err_embed = self._create_embed(interaction, "⚠️ Błąd Kolejki", "Wystąpił błąd podczas wyświetlania kolejki (prawdopodobnie za długa).", discord.Color.red())
            await interaction.followup.send(embed=err_embed, ephemeral=True)
    # ---------- KONIEC POPRAWIONEJ FUNKCJI ----------

    async def cog_unload(self):
        print("[MusicCog] Rozpoczynam zwalnianie zasobów Music Cog...")
        if hasattr(self, 'process_executor') and self.process_executor:
            print("[MusicCog] Zamykanie ProcessPoolExecutor...")
            try:
                self.process_executor.shutdown(wait=True, cancel_futures=True) 
                print("[MusicCog] ProcessPoolExecutor zamknięty.")
            except Exception as e: print(f"[MusicCog][Error] Błąd podczas zamykania ProcessPoolExecutor: {e}")
        
        print("[MusicCog] Czyszczenie stanów dla wszystkich aktywnych gildii...")
        guild_ids = list(self.guild_states.keys())
        for guild_id in guild_ids:
            print(f"[MusicCog] Czyszczenie stanu dla gildii {guild_id} podczas cog_unload.")
            state = self.guild_states.get(guild_id) # Use .get for safety
            if state and state.get("now_playing_message_view"):
                try: state["now_playing_message_view"].stop()
                except: pass
            await self._cleanup_guild_state(guild_id) 
        print("[MusicCog] Zwalnianie zasobów Music Cog zakończone.")


async def setup(bot: commands.Bot):
    print("[MusicCog_Setup] Rozpoczynam konfigurację Music Cog...")
    if not discord.opus.is_loaded():
        opus_lib_names = ['libopus.so.0', 'libopus.so', 'opus', 'libopus-0.x64.dll', 'opus.dll', 'libopus.0.dylib']
        cog_dir = os.path.dirname(os.path.abspath(__file__))
        opus_paths_to_try = [os.path.join(cog_dir, name) for name in opus_lib_names]
        bot_main_dir = cog_dir
        try:
            # Try to get main bot directory for opus lookup
            main_module = __import__('__main__')
            if hasattr(main_module, '__file__') and main_module.__file__:
                 bot_main_dir_candidate = os.path.dirname(os.path.abspath(main_module.__file__))
                 if os.path.isdir(bot_main_dir_candidate) and bot_main_dir_candidate != cog_dir:
                    bot_main_dir = bot_main_dir_candidate
                    for name in opus_lib_names: opus_paths_to_try.append(os.path.join(bot_main_dir, name))
        except Exception as e: 
            print(f"[MusicCog_Setup][OpusPath] Problem z __main__ przy szukaniu ścieżki bota: {e}")


        opus_paths_to_try.extend(opus_lib_names) # Add bare names for system PATH
        opus_paths_to_try = list(dict.fromkeys(opus_paths_to_try)) # Remove duplicates
        loaded_opus_path = None
        for path_or_name in opus_paths_to_try:
            if discord.opus.is_loaded(): break 
            try:
                discord.opus.load_opus(path_or_name)
                if discord.opus.is_loaded():
                    loaded_opus_path = path_or_name; break
            except (discord.opus.OpusNotLoaded, OSError): pass # Common errors
            except Exception as e:  # Catch any other error during load attempt
                print(f"[MusicCog_Setup][OpusLoad] Niespodziewany błąd ładowania Opus z '{path_or_name}': {e}")

        if not discord.opus.is_loaded():
            msg = ("[MusicCog_Setup] !!! KRYTYCZNY BŁĄD: Nie można załadować biblioteki Opus. "
                   "Funkcje muzyczne nie będą działać. Upewnij się, że libopus jest zainstalowany "
                   "lub plik .dll/.so/.dylib znajduje się w odpowiednim miejscu. Sprawdzone ścieżki/nazwy: "
                   + ", ".join(opus_paths_to_try[:10]) + ("..." if len(opus_paths_to_try) > 10 else ""))
            print(msg)
            raise discord.opus.OpusNotLoaded(msg) 
        else: print(f"[MusicCog_Setup] Opus załadowany pomyślnie (ze ścieżki/nazwy: {loaded_opus_path if loaded_opus_path else 'System/Nieznana'}).")

    music_cog_instance = Music(bot)
    await bot.add_cog(music_cog_instance)
    print("[COGS] Music cog załadowany pomyślnie.")