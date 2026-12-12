import asyncio, discord
from discord.ui import View, Button
from loghelper.issues.builder import IssueBuilder

class Paginator(View):
    def __init__(self, messages: list[str], builder: IssueBuilder, post: discord.Message):
        super().__init__()
        self.timeout = 180
        self.disable_on_timeout = True
        self.page = 0
        self.uploaded = False
        self._messages = messages
        self.builder = builder
        self.post = post
        self.reupload_url = None
        self.back_button = self.get_item("back")
        self.next_button = self.get_item("next")
        self.update_arrow_buttons()
        upload_button = self.get_item("upload")
        self._uploading = False
        if isinstance(upload_button, Button):
            if (not self.builder.log.leaked_pc_username
                and (not self.builder.log.is_maybe_log
                     or self.builder.has("error", "leaked_session_id_token"))
            ):
                self.remove_item(upload_button)
            else:
                upload_button.disabled = (
                    self.uploaded
                    or self.builder.has("top_info", "uploaded_log")
                    or self.builder.has("top_info", "uploaded_log_2")
                )

        if (not isinstance(upload_button, Button)
            or upload_button not in self.children
            or upload_button.disabled
        ):
            self.builder.log = None

    def update_arrow_buttons(self):
        if len(self._messages) <= 1:
            for button in (self.back_button, self.next_button):
                if isinstance(button, Button) and button in self.children:
                    self.remove_item(button)
        else:
            for button in (self.back_button, self.next_button):
                if isinstance(button, Button) and button not in self.children:
                    self.add_item(button)
            self.back_button.disabled = (self.page == 0)
            self.next_button.disabled = (self.page == len(self._messages) - 1)

    async def edit_message(self, interaction: discord.Interaction):
        embed = interaction.message.embeds[0]
        embed.description = self._messages[self.page]

        footer = []
        if len(self._messages) > 1:
            footer.append(f"Page {self.page + 1}/{len(self._messages)}")
        if len(self.builder.footer) > 0:
            footer.append(self.builder.footer)
        footer = " • ".join(footer)
        embed.set_footer(text=footer)

        if interaction.response.is_done():
            return await interaction.edit_original_response(
                content="" if self.reupload_url is None else f"<{self.reupload_url}>",
                embeds=[embed],
                view=self,
            )
        else:
            return await interaction.response.edit_message(
                content="" if self.reupload_url is None else f"<{self.reupload_url}>",
                embeds=[embed],
                view=self,
            )

    @discord.ui.button(emoji="⬅️", custom_id="back", disabled=True)
    async def back_callback(self, button: Button, interaction: discord.Interaction):
        if interaction.user.id != self.post.author.id:
            return await interaction.response.send_message("You're not the original poster of this log.", ephemeral=True)
        if self.page == 0: return
        self.page -= 1
        self.update_arrow_buttons()
        return await self.edit_message(interaction)
    
    @discord.ui.button(emoji="➡️", custom_id="next", disabled=True)
    async def next_callback(self, button: Button, interaction: discord.Interaction):
        if interaction.user.id != self.post.author.id:
            return await interaction.response.send_message("You're not the original poster of this log.", ephemeral=True)
        if self.page == len(self._messages) - 1: return
        self.page += 1
        self.update_arrow_buttons()
        return await self.edit_message(interaction)
    
    @discord.ui.button(label="Upload to mclo.gs", emoji="📜", custom_id="upload", disabled=True)
    async def upload_callback(self, button: Button, interaction: discord.Interaction):
        if interaction.user.id != self.post.author.id:
            return await interaction.response.send_message("You're not the original poster of this log.", ephemeral=True)
        if self._uploading or button.disabled:
            return await interaction.response.defer()
        if self.builder.log is None:
            return await interaction.response.send_message("This log is no longer available for reupload.", ephemeral=True)
        self._uploading = True
        
        try:
            await interaction.response.defer()
            includes, self.reupload_url = await asyncio.to_thread(self.builder.log.upload)
            if not self.reupload_url:
                raise RuntimeError("Failed to re-upload log.")
            self.builder.top_info("uploaded_log" + ("_2" if includes else ""), self.reupload_url)
            self._messages = self.builder.build()
            self.page = min(self.page, len(self._messages) - 1)
            self.update_arrow_buttons()
            button.disabled = True
            self.builder.log = None
            await self.edit_message(interaction)
            try: await self.post.delete(reason="Re-uploaded log.")
            except discord.Forbidden: pass
        except (discord.errors.NotFound, RuntimeError):
            try:
                return await interaction.followup.send("Something went wrong while re-uploading this log. Try again.", ephemeral=True)
            except (discord.errors.NotFound, discord.errors.InteractionResponded): pass
        finally:
            self._uploading = False
