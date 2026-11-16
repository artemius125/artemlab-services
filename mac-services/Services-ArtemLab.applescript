on run
	set serviceNames to {}
	set serviceIDs to {}
	set foundFiles to do shell script "/usr/bin/find /Library/LaunchDaemons -maxdepth 1 -name 'home.artemlab.*.plist' -print"
	if foundFiles is "" then
		display dialog "Самописных служб пока нет. Будущие приложения будут появляться здесь после установки их конфигураций launchd." buttons {"OK"} default button "OK" with title "Сервисы ArtemLab"
		return
	end if
	repeat with jobPath in paragraphs of foundFiles
		set jobID to do shell script "/usr/bin/basename " & quoted form of (jobPath as text) & " .plist"
		set end of serviceIDs to jobID
		if jobID is "home.artemlab.voice-journal" then
            set end of serviceNames to "Бортовой журнал"
        else if jobID is "home.artemlab.task-tracker" then
            set end of serviceNames to "Task Tracker — список дел"
        else if jobID is "home.artemlab.personal-apps-backup" then
            set end of serviceNames to "Ежедневные копии журнала и задач"
        else
            set end of serviceNames to jobID
        end if
	end repeat
	repeat
		set picked to choose from list serviceNames with title "Сервисы ArtemLab" with prompt "Выберите приложение:" OK button name "Далее" cancel button name "Закрыть"
		if picked is false then return
		set selectedName to item 1 of picked
		set serviceID to ""
		repeat with i from 1 to count serviceNames
			if item i of serviceNames is selectedName then set serviceID to item i of serviceIDs
		end repeat
		if serviceID is "" then return
		set availableActions to {"Проверить состояние", "Включить", "Выключить", "Перезапустить"}
        set appFolder to ""
        set appKey to ""
        set appURL to ""
        if serviceID is "home.artemlab.voice-journal" then
            set appFolder to "/Users/artem/Servers/Voice Journal"
            set appKey to "journal"
            set appURL to "https://serenely-prospering-planthopper.cloudpub.ru/"
        else if serviceID is "home.artemlab.task-tracker" then
            set appFolder to "/Users/artem/Servers/Task Tracker"
            set appKey to "tasks"
            set appURL to "https://impolitely-believable-accentor.cloudpub.ru/"
        end if
        if appFolder is not "" then set availableActions to availableActions & {"Открыть сайт", "Папка данных", "Исходники", "Резервные копии", "Журналы работы", "Сделать резервную копию"}
        set pickedAction to choose from list availableActions with title "Сервисы ArtemLab" with prompt selectedName OK button name "Выполнить" cancel button name "Назад"
		if pickedAction is not false then
			set chosenAction to item 1 of pickedAction
			set plistPath to "/Library/LaunchDaemons/" & serviceID & ".plist"
			set quotedPath to quoted form of plistPath
			try
				if chosenAction is "Открыть сайт" then
                    open location appURL
                else if chosenAction is "Папка данных" then
                    do shell script "/usr/bin/open " & quoted form of (appFolder & "/Data")
                else if chosenAction is "Исходники" then
                    do shell script "/usr/bin/open " & quoted form of (appFolder & "/Source")
                else if chosenAction is "Резервные копии" then
                    do shell script "/usr/bin/open " & quoted form of (appFolder & "/Backups")
                else if chosenAction is "Журналы работы" then
                    do shell script "/usr/bin/open " & quoted form of (appFolder & "/Logs")
                else if chosenAction is "Сделать резервную копию" then
                    do shell script "/opt/local/bin/python3.12 -I -B /Users/artem/Servers/Tools/backup.py " & quoted form of appKey
                    display dialog "Резервная копия сохранена в папке Backups. Проверка SQLite пройдена." buttons {"OK"} default button "OK" with title "Сервисы ArtemLab"
                else if chosenAction is "Проверить состояние" then
					set resultText to do shell script "/bin/launchctl list " & quoted form of serviceID & " 2>/dev/null || echo ARTEMLAB_STOPPED" with administrator privileges
					if resultText contains "ARTEMLAB_STOPPED" then
						display dialog selectedName & return & return & "Выключено." buttons {"OK"} default button "OK" with title "Сервисы ArtemLab"
					else if resultText contains "PID" then
						display dialog selectedName & return & return & "Работает." buttons {"OK"} default button "OK" with title "Сервисы ArtemLab"
					else
						display dialog selectedName & return & return & "Служба загружена, процесс не запущен. Подождите несколько секунд или выберите перезапуск." buttons {"OK"} default button "OK" with title "Сервисы ArtemLab"
					end if
				else
					if chosenAction is "Выключить" then
						set scriptText to "/bin/launchctl unload -w " & quotedPath & "; /usr/libexec/PlistBuddy -c 'Set :Disabled true' " & quotedPath & " 2>/dev/null || /usr/libexec/PlistBuddy -c 'Add :Disabled bool true' " & quotedPath
					else
						set scriptText to "/bin/launchctl unload " & quotedPath & " >/dev/null 2>&1; /usr/libexec/PlistBuddy -c 'Set :Disabled false' " & quotedPath & " 2>/dev/null || /usr/libexec/PlistBuddy -c 'Add :Disabled bool false' " & quotedPath & "; /bin/launchctl load -w " & quotedPath
					end if
					do shell script scriptText with administrator privileges
					delay 2
					if chosenAction is "Выключить" then
						display dialog selectedName & return & return & "Выключено. Автозапуск отключён. Чтобы вернуть его, выберите «Включить»." buttons {"OK"} default button "OK" with title "Сервисы ArtemLab"
					else
						set statusText to do shell script "/bin/launchctl list " & quoted form of serviceID with administrator privileges
						if statusText contains "PID" then
							display dialog selectedName & return & return & "Работает. Автозапуск включён." buttons {"OK"} default button "OK" with title "Сервисы ArtemLab"
						else
							display dialog "Команда отправлена, но процесс ещё не запущен. Проверьте состояние через несколько секунд." buttons {"OK"} default button "OK" with title "Сервисы ArtemLab"
						end if
					end if
				end if
			on error errText number errNum
				if errNum is not -128 then display dialog "Не удалось выполнить действие. Служба может быть выключена." & return & return & errText buttons {"OK"} default button "OK" with title "Сервисы ArtemLab" with icon caution
			end try
		end if
	end repeat
end run

