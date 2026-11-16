@interface PanelBackground:NSView @end
@implementation PanelBackground
-(void)drawRect:(NSRect)r{[[NSColor colorWithCalibratedWhite:.93 alpha:1]set];NSRectFill([self bounds]);NSGradient *header=[[[NSGradient alloc]initWithStartingColor:[NSColor colorWithCalibratedWhite:.86 alpha:1]endingColor:[NSColor colorWithCalibratedWhite:.98 alpha:1]]autorelease];[header drawInRect:NSMakeRect(0,632,[self bounds].size.width,90)angle:90];[[NSColor colorWithCalibratedWhite:.67 alpha:1]set];NSRectFill(NSMakeRect(0,631,[self bounds].size.width,1));[[NSColor whiteColor]set];NSRectFill(NSMakeRect(0,630,[self bounds].size.width,1));
 NSGradient *side=[[[NSGradient alloc]initWithStartingColor:[NSColor colorWithCalibratedRed:.84 green:.88 blue:.92 alpha:1]endingColor:[NSColor colorWithCalibratedRed:.94 green:.96 blue:.98 alpha:1]]autorelease];[side drawInRect:NSMakeRect(20,72,265,550)angle:90];
 NSShadow *shadow=[[[NSShadow alloc]init]autorelease];[shadow setShadowColor:[NSColor colorWithCalibratedWhite:0 alpha:.12]];[shadow setShadowBlurRadius:5];[shadow setShadowOffset:NSMakeSize(0,-2)];[NSGraphicsContext saveGraphicsState];[shadow set];NSBezierPath *card=[NSBezierPath bezierPathWithRoundedRect:NSMakeRect(298,80,764,548)xRadius:10 yRadius:10];[[NSColor colorWithCalibratedWhite:.985 alpha:1]set];[card fill];[NSGraphicsContext restoreGraphicsState];[[NSColor colorWithCalibratedWhite:.76 alpha:1]set];[card setLineWidth:1];[card stroke];[[NSColor colorWithCalibratedWhite:.79 alpha:1]set];NSRectFill(NSMakeRect(312,397,730,1));}
@end
@interface MetricCard:NSView @end
@implementation MetricCard
-(void)drawRect:(NSRect)dirty{NSRect rect=NSInsetRect([self bounds],2,2);NSBezierPath *path=[NSBezierPath bezierPathWithRoundedRect:rect xRadius:6 yRadius:6];[NSGraphicsContext saveGraphicsState];[path addClip];NSGradient *g=[[[NSGradient alloc]initWithStartingColor:[NSColor colorWithCalibratedRed:.9 green:.93 blue:.96 alpha:1]endingColor:[NSColor whiteColor]]autorelease];[g drawInRect:rect angle:90];[NSGraphicsContext restoreGraphicsState];[[NSColor colorWithCalibratedRed:.70 green:.75 blue:.80 alpha:1]set];[path setLineWidth:1];[path stroke];[[NSColor whiteColor]set];NSRectFill(NSMakeRect(9,[self bounds].size.height-4,[self bounds].size.width-18,1));}
@end
@interface EditorBackground:NSView @end
@implementation EditorBackground
-(void)drawRect:(NSRect)r{NSGradient *g=[[[NSGradient alloc]initWithStartingColor:[NSColor colorWithCalibratedWhite:.92 alpha:1]endingColor:[NSColor colorWithCalibratedWhite:.99 alpha:1]]autorelease];[g drawInRect:[self bounds]angle:90];}
@end
