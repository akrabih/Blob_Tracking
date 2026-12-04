"""Grid note and keyboard shortcuts around the native camera preview."""
import cv2 as cv

HEADER=52
FOOTER=62
BACKGROUND=(25,26,30)
TEXT=(238,240,242)
MUTED=(165,171,180)
ACCENT=(170,225,100)


def text(image,value,point,scale=.45,color=TEXT,thickness=1):
    cv.putText(image,value,point,cv.FONT_HERSHEY_SIMPLEX,scale,color,thickness,cv.LINE_AA)


def draw_display(frame, controls):
    height,width=frame.shape[:2]
    canvas=cv.copyMakeBorder(frame,HEADER,FOOTER,0,0,cv.BORDER_CONSTANT,value=BACKGROUND)
    note=(controls.get('performance') or {}).get('label','No key held')
    text(canvas,'Blob Grid / '+note,(16,32),.6,ACCENT,2)
    text(canvas,'S Select   P Panel   Space Mute   Q Quit',(16,HEADER+height+24),.43,MUTED)
    text(canvas,'Hold cell: sustain | Leave target: release',(16,HEADER+height+47),.4,MUTED)
    return canvas
