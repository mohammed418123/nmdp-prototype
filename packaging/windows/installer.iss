; برنامج تثبيت ويندوز (Inno Setup) يضم مجلد PyInstaller في ملف EXE واحد
[Setup]
AppName=منصة الدواء الوطنية
AppVersion=0.1.0
DefaultDirName={autopf}\NMDP
DefaultGroupName=منصة الدواء الوطنية
OutputBaseFilename=NMDP-Setup
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
[Languages]
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"
[Files]
Source: "..\..\dist\NMDP\*"; DestDir: "{app}"; Flags: recursesubdirs
[Icons]
Name: "{group}\منصة الدواء الوطنية"; Filename: "{app}\NMDP.exe"
Name: "{autodesktop}\منصة الدواء الوطنية"; Filename: "{app}\NMDP.exe"
[Run]
Filename: "{app}\NMDP.exe"; Description: "شغّل النظام الآن"; Flags: postinstall nowait
