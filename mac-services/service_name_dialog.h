#import "service_names.h"
#import <Cocoa/Cocoa.h>
static BOOL ALPromptServiceName(NSString *label, NSString *current) {
  if (![label length])
    return NO;
  NSAlert *a = [[[NSAlert alloc] init] autorelease];
  [a setMessageText:@"Переименовать службу"];
  [a setInformativeText:
          @"Это имя будет показано в службах, туннелях и настройках. Работа "
          @"приложения, адрес и история сохраняются."];
  NSTextField *field = [[[NSTextField alloc]
      initWithFrame:NSMakeRect(0, 0, 430, 26)] autorelease];
  [field setStringValue:ALServiceName(label, current)];
  [a setAccessoryView:field];
  [a addButtonWithTitle:@"Переименовать"];
  [a addButtonWithTitle:@"Отмена"];
  [[a window] setInitialFirstResponder:field];
  while ([a runModal] == NSAlertFirstButtonReturn) {
    NSString *name = [[field stringValue]
        stringByTrimmingCharactersInSet:[NSCharacterSet
                                            whitespaceAndNewlineCharacterSet]];
    if (![name length] || [name length] > 80 ||
        [name rangeOfCharacterFromSet:[NSCharacterSet controlCharacterSet]]
                .location != NSNotFound) {
      [a setInformativeText:
              @"Введите имя от 1 до 80 символов без переводов строк."];
      continue;
    }
    NSString *path = ALServiceNamesPath();
    NSMutableDictionary *names = [NSMutableDictionary
        dictionaryWithDictionary:[NSDictionary
                                     dictionaryWithContentsOfFile:path]
                                     ?: [NSDictionary dictionary]];
    [names setObject:name forKey:label];
    if ([names writeToFile:path atomically:YES]) {
      chmod([path fileSystemRepresentation], 0600);
      return YES;
    }
    [a setInformativeText:@"Имя не сохранено. Проверьте доступ к личной папке "
                          @"Servers/Tools."];
  }
  return NO;
}
