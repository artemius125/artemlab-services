#import "status_cell.h"

static NSDictionary *ALRowAttributes(BOOL selected) {
    NSMutableParagraphStyle *paragraph = [[[NSMutableParagraphStyle alloc] init] autorelease];
    [paragraph setLineBreakMode:NSLineBreakByWordWrapping];
    [paragraph setLineSpacing:1];
    return [NSDictionary dictionaryWithObjectsAndKeys:
            [NSFont systemFontOfSize:13], NSFontAttributeName,
            selected ? [NSColor alternateSelectedControlTextColor] : [NSColor controlTextColor], NSForegroundColorAttributeName,
            paragraph, NSParagraphStyleAttributeName, nil];
}
CGFloat ALStatusRowHeight(NSString *name, CGFloat width) {
    NSRect text = [name boundingRectWithSize:NSMakeSize(MAX(65, width-40),1000)
                                   options:NSStringDrawingUsesLineFragmentOrigin attributes:ALRowAttributes(NO)];
    return MAX(36, ceil(text.size.height)+18);
}
@implementation ALStatusCell
-(void)drawInteriorWithFrame:(NSRect)frame inView:(NSView*)view {
    NSDictionary *value = [self objectValue];
    if (![value isKindOfClass:[NSDictionary class]]) return;
    NSString *name = [value objectForKey:@"name"] ?: @"";
    NSString *state = [value objectForKey:@"state"] ?: @"stopped";
    NSColor *color = [state isEqual:@"running"] ? [NSColor colorWithCalibratedRed:.22 green:.68 blue:.30 alpha:1] :
                     [state isEqual:@"waiting"] ? [NSColor colorWithCalibratedRed:.95 green:.66 blue:.12 alpha:1] :
                     [state isEqual:@"error"] ? [NSColor colorWithCalibratedRed:.85 green:.25 blue:.21 alpha:1] :
                     [NSColor colorWithCalibratedWhite:.60 alpha:1];
    NSDictionary *attributes = ALRowAttributes([self isHighlighted]);
    CGFloat width = MAX(65,frame.size.width-40);
    NSRect measured = [name boundingRectWithSize:NSMakeSize(width,1000)
                                        options:NSStringDrawingUsesLineFragmentOrigin attributes:attributes];
    CGFloat textHeight = ceil(measured.size.height);
    CGFloat top = floor(NSMidY(frame)-textHeight/2);
    NSRect text = NSMakeRect(frame.origin.x+31,top,width,textHeight+1);
    [name drawWithRect:text options:NSStringDrawingUsesLineFragmentOrigin attributes:attributes];
    // NSTableView is flipped. Centre the lamp on the first text line, including
    // when the title wraps. Use the very same font and width for sizing/drawing.
    CGFloat lineHeight = [@"Ag" sizeWithAttributes:ALRowAttributes(NO)].height;
    NSRect lamp = NSMakeRect(frame.origin.x+12, floor(top+lineHeight/2-4.5),9,9);
    NSBezierPath *circle = [NSBezierPath bezierPathWithOvalInRect:lamp];
    NSGradient *gradient = [[[NSGradient alloc] initWithStartingColor:[color blendedColorWithFraction:.3 ofColor:[NSColor whiteColor]] endingColor:color] autorelease];
    [gradient drawInBezierPath:circle angle:90];
    [[NSColor colorWithCalibratedWhite:.23 alpha:.65] set]; [circle setLineWidth:.6]; [circle stroke];
}
-(id)accessibilityAttributeValue:(NSString*)attribute {
    if ([attribute isEqual:NSAccessibilityValueAttribute]) {
        NSDictionary *value=[self objectValue];
        if ([value isKindOfClass:[NSDictionary class]]) return [NSString stringWithFormat:@"%@. %@",[value objectForKey:@"name"],[value objectForKey:@"description"] ?: @""];
    }
    return [super accessibilityAttributeValue:attribute];
}
@end
