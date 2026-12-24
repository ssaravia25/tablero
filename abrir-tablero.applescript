-- Abre el Tablero como ventana propia (modo app de Chrome).
-- Si el servidor no responde, lo despierta vía launchd.
on run
	set u to "http://127.0.0.1:7777/"
	try
		do shell script "curl -s -m 2 -o /dev/null " & u
	on error
		do shell script "launchctl kickstart gui/$(id -u)/com.tablero >/dev/null 2>&1 || true; sleep 2"
	end try
	try
		do shell script "test -d '/Applications/Google Chrome.app' && open -na 'Google Chrome' --args --app=" & u
	on error
		open location u
	end try
end run
