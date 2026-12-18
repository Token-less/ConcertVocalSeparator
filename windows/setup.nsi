Unicode True
RequestExecutionLevel user
!include "MUI2.nsh"
!include "nsDialogs.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!define TITLE "AI 演唱会歌声分离"
!define REG "Software\Microsoft\Windows\CurrentVersion\Uninstall\ConcertVocalSeparator"
Name "${TITLE} V1.0"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\ConcertVocalSeparator"
SetCompressor zlib
ShowInstDetails show
Var dataPath
Var status
!define MUI_ICON "${PAYLOAD}\app.ico"
!define MUI_UNICON "${PAYLOAD}\app.ico"
!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_WELCOME
!define MUI_DIRECTORYPAGE_VARIABLE $dataPath
!define MUI_PAGE_HEADER_TEXT "数据存储目录"
!define MUI_PAGE_HEADER_SUBTEXT "选择用于保存上传素材、处理结果和日志的空文件夹"
!define MUI_DIRECTORYPAGE_TEXT_TOP "默认保存在用户目录。请选择程序目录之外的独立空文件夹，安装后可在存储设置中迁移数据。"
!define MUI_PAGE_CUSTOMFUNCTION_PRE skipSaved
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE checkData
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION runApp
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Function .onInit
  StrCpy $dataPath "$PROFILE\ConcertVocalSeparator\Data"
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "需要 64 位 Windows。"
    Abort
  ${EndIf}
FunctionEnd

Function skipSaved
  IfFileExists "$LOCALAPPDATA\ConcertVocalSeparator\storage.txt" 0 +2
  Abort
FunctionEnd

Function checkData
  IfFileExists "$dataPath\.concert-voice" done
  IfFileExists "$dataPath\*.*" 0 done
  FindFirst $0 $1 "$dataPath\*.*"
  loop:
    StrCmp $1 "" finish
    StrCmp $1 "." next
    StrCmp $1 ".." next
    FindClose $0
    MessageBox MB_ICONEXCLAMATION "请选择独立的空文件夹。"
    Abort
  next:
    FindNext $0 $1
    Goto loop
  finish:
    FindClose $0
  done:
FunctionEnd

Function runApp
  SetOutPath "$INSTDIR\app"
  Exec '"$INSTDIR\app\python\pythonw.exe" -E -s -B -X utf8 desktop.py'
FunctionEnd

Section
  SetOutPath "$INSTDIR\app"
  DetailPrint "正在解压 CPU 环境和程序…"
  SetDetailsPrint none
  File /r /x __pycache__ /x *.pyc "${PAYLOAD}\*"
  SetDetailsPrint both
  StrCpy $status 1
  nsExec::ExecToLog `"$INSTDIR\app\python\python.exe" -I -B -c "import ctypes; ctypes.WinDLL('msvcp140.dll'); ctypes.WinDLL('msvcp140_1.dll')"`
  Pop $status
  ${If} $status != 0
    DetailPrint "安装 Microsoft Visual C++ 运行库…"
    InitPluginsDir
    File "/oname=$PLUGINSDIR\runtime.exe" "${PAYLOAD}\..\runtime.exe"
    ClearErrors
    ExecWait '"$PLUGINSDIR\runtime.exe" /install /passive /norestart' $status
    ${If} ${Errors}
    ${OrIf} $status != 0
      MessageBox MB_ICONEXCLAMATION|MB_OK "请完成 Microsoft Visual C++ x64 运行库安装，必要时重启后再运行 Setup。" /SD IDOK
      SetErrorLevel 1
      Abort
    ${EndIf}
  ${EndIf}
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${REG}" "DisplayName" "${TITLE}"
  WriteRegStr HKCU "${REG}" "DisplayVersion" "V1.0"
  WriteRegStr HKCU "${REG}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${REG}" "DisplayIcon" "$INSTDIR\app\app.ico"
  CreateDirectory "$SMPROGRAMS\${TITLE}"
  CreateShortcut "$SMPROGRAMS\${TITLE}\${TITLE}.lnk" "$INSTDIR\app\python\pythonw.exe" '-E -s -B -X utf8 desktop.py' "$INSTDIR\app\app.ico" 0
  CreateShortcut "$DESKTOP\${TITLE}.lnk" "$INSTDIR\app\python\pythonw.exe" '-E -s -B -X utf8 desktop.py' "$INSTDIR\app\app.ico" 0
  StrCpy $0 "mirror"
  again:
  DetailPrint "配置 CPU 环境，下载并校验 MelBand…"
  StrCpy $status 1
  nsExec::Exec '"$INSTDIR\app\python\python.exe" -E -s -B -X utf8 desktop.py $0 "$dataPath"'
  Pop $status
  ${If} $status != 0
    MessageBox MB_YESNOCANCEL|MB_ICONEXCLAMATION "初始化失败。请检查目录、网络和磁盘空间。选择“是”用镜像源重试，“否”用官方源重试。" /SD IDCANCEL IDYES mirror IDNO official
    SetErrorLevel 1
    Abort
  ${EndIf}
  Goto done
  mirror:
    StrCpy $0 "mirror"
    Goto again
  official:
    StrCpy $0 "official"
    Goto again
  done:
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\${TITLE}.lnk"
  Delete "$SMPROGRAMS\${TITLE}\${TITLE}.lnk"
  RMDir "$SMPROGRAMS\${TITLE}"
  DeleteRegKey HKCU "${REG}"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
