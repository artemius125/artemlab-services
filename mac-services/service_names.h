// One user-owned display name per stable launchd identity; no runtime changes.
#import <Cocoa/Cocoa.h>
#include <sys/stat.h>
#ifndef ARTEMLAB_SERVICE_NAMES_PATH
#define ARTEMLAB_SERVICE_NAMES_PATH [NSHomeDirectory()stringByAppendingPathComponent:@"Servers/Tools/Service-names.plist"]
#endif
static NSString*ALServiceNamesPath(){return ARTEMLAB_SERVICE_NAMES_PATH;}
static NSString*ALServiceName(NSString*label,NSString*fallback){
 if(![label length])return fallback?:@"Служба";
 NSString*name=[[NSDictionary dictionaryWithContentsOfFile:ALServiceNamesPath()]objectForKey:label];
 if([name isKindOfClass:[NSString class]]&&[name length])return name;
 NSDictionary*defaults=[NSDictionary dictionaryWithObjectsAndKeys:@"Бортовой журнал",@"home.artemlab.voice-journal",@"Task Tracker",@"home.artemlab.task-tracker",@"RepoVault",@"home.artemlab.repovault",@"Охлаждение Mac mini",@"home.artemlab.cooling",@"Защита SSH",@"home.artemlab.fail2ban",@"Резервное копирование",@"home.artemlab.personal-apps-backup",nil];
 name=[defaults objectForKey:label];if(name)return name;
 NSDictionary*job=[NSDictionary dictionaryWithContentsOfFile:[[@"/Library/LaunchDaemons"stringByAppendingPathComponent:label]stringByAppendingPathExtension:@"plist"]];
 return[job objectForKey:@"Comment"]?:fallback?:label;
}
static BOOL ALPromptServiceName(NSString*label,NSString*current){
 if(![label length])return NO;
 NSAlert*a=[[[NSAlert alloc]init]autorelease];[a setMessageText:@"Переименовать службу"];[a setInformativeText:@"Это имя будет показано в службах, туннелях и настройках. Работа приложения, адрес и история сохраняются."];
 NSTextField*field=[[[NSTextField alloc]initWithFrame:NSMakeRect(0,0,430,26)]autorelease];[field setStringValue:ALServiceName(label,current)];[a setAccessoryView:field];[a addButtonWithTitle:@"Переименовать"];[a addButtonWithTitle:@"Отмена"];[[a window]setInitialFirstResponder:field];
 while([a runModal]==NSAlertFirstButtonReturn){NSString*name=[[field stringValue]stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
  if(![name length]||[name length]>80||[name rangeOfCharacterFromSet:[NSCharacterSet controlCharacterSet]].location!=NSNotFound){[a setInformativeText:@"Введите имя от 1 до 80 символов без переводов строк."];continue;}
  NSString*path=ALServiceNamesPath();NSMutableDictionary*names=[NSMutableDictionary dictionaryWithDictionary:[NSDictionary dictionaryWithContentsOfFile:path]?:[NSDictionary dictionary]];[names setObject:name forKey:label];
  if([names writeToFile:path atomically:YES]){chmod([path fileSystemRepresentation],0600);return YES;}
  [a setInformativeText:@"Имя не сохранено. Проверьте доступ к личной папке Servers/Tools."];
 }
 return NO;
}
