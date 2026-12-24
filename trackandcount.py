# python -u trackandcount.py input.mp4 0 24000000000000 cue.mp4 heatmap.mp4 thre.mp4 [mask.png]

import numpy as np
import cv2 as cv
import sys
import cmapy
import ffmpegcv
from packaging import version
from scipy import stats

COEF_FADE_IN  = 1.00
COEF_FADE_OUT = 0.90
HEATMAP_CEIL= COEF_FADE_IN * 60 # persistence presence is acknowledges if blob persists for at least 1 second
threshold_value = 13 # good place to start

framenum = 0
window_name = "uget2"
cv.namedWindow(window_name)

cap = cv.VideoCapture(sys.argv[1])
width = int(cap.get(cv.CAP_PROP_FRAME_WIDTH))
height = int(cap.get(cv.CAP_PROP_FRAME_HEIGHT))
fps = cap.get(cv.CAP_PROP_FPS)
frame_length = int(cap.get(cv.CAP_PROP_FRAME_COUNT))
print("input video is: {}x{} @{} {}".format(width, height, fps, frame_length))
startframe = int(sys.argv[2])
cap.set(cv.CAP_PROP_POS_FRAMES, float(startframe))
framenum = startframe
lastframe = int(sys.argv[3])

heatmap = np.zeros([height, width], dtype=np.single)
heatmap_cue = np.full([height, width], 255, dtype=np.uint8)
tempcount = np.zeros(60, dtype=np.uint)
mask_col = np.full([height, width, 3], (255,255,255), dtype=np.uint8)
mask = np.full([height, width], 255, dtype=np.uint8)
key=ord('p')

#------ setting the capilary mask
color= (0,0,0)
mask_points=[]

# reference for mask, first frame to be read
ret, current_col = cap.read()
ref= cv.cvtColor(current_col, cv.COLOR_BGR2GRAY) 

def mouse_callback(event, x, y, flags, param):
    global mask_col, color
    if event == cv.EVENT_LBUTTONDOWN:
        mask_points.append((x, y))
        #print(f"Clicked at position: ({x}, {y})")
        cv.circle(mask_col, (x,y), 4, (0,200,0), -1)
    if len(mask_points) > 2:
        mask_contour= np.array(mask_points)
        cv.fillPoly(mask_col, pts=[mask_contour], color=(0,0,0))
        cv.fillPoly(mask, pts=[mask_contour], color=(0))
cv.setMouseCallback(window_name, mouse_callback)

# drawing the mask
print("argv {len(sys.argv)}")

if len(sys.argv) > 7:
    mask= cv.imread(sys.argv[7], cv.IMREAD_GRAYSCALE)
    print(f"loaded mask {sys.argv[7]}")
    # cv.imshow("mask", mask)
    # key = cv.waitKey(30000) & 0xff
else:
    while (key != ord('s')):
        # draw over mask_col with the dots
        cv.imshow(window_name, cv.bitwise_and(current_col, mask_col))
        key = cv.waitKey(1) & 0xff
        if key==27: # bail out
            quit()
        elif key==ord('c'): # clear masks
            mask_points=[]
            mask_col = np.full([height, width, 3], (255,255,255), dtype=np.uint8)
            mask = np.full([height, width], 255, dtype=np.uint8)
        elif key==ord('s'): # start analysis
            cv.imwrite("mask.png", mask)
            cv.setMouseCallback(window_name, lambda *args : None)
            cv.destroyAllWindows()    
            key=ord('-') # unlikely to press this 
            break

#print('time,count,heatmap_#min,heatmap_min,detection_cx,detection_cy,heatmap_cx,heatmap_cy,threshold')
vid_cue = ffmpegcv.VideoWriter(sys.argv[4], 'h264')
vid_heat = ffmpegcv.VideoWriter(sys.argv[5],'h264')
vid_thre = ffmpegcv.VideoWriter(sys.argv[6],'h264')

# --- main routine
framenum = startframe
while (framenum < lastframe) and (framenum < frame_length - 1):
    ret, current_col = cap.read()
    current = cv.cvtColor(current_col, cv.COLOR_BGR2GRAY)
    
    # keep the ref (reference background) the brightest, apply the mask
    ref = np.maximum(ref, current)
    
    # uget2 detection: background substraction and thresholding
    diff = cv.absdiff(current, ref)
    cue = cv.bitwise_and(diff, mask)
    
    # this set 'is mask to zero'
    #cue_nonzero = cue[cue > 0] 
    #threshold_value, _= cv.threshold(cue_nonzero, 0, 255, cv.THRESH_TRIANGLE)
    #ret, cue_raw= cv.threshold(cue, threshold_value, 250, cv.THRESH_BINARY)
    
    # this set is global treshold, mask later
    threshold_value, cue_temp = cv.threshold(cue, 0, 250, cv.THRESH_TRIANGLE)
    cue_raw = cv.bitwise_and(cue_temp, mask)
    
    # lets try different thresholding techniques
    #cue_mean = cv.adaptiveThreshold(cue,250,cv.ADAPTIVE_THRESH_MEAN_C, cv.THRESH_BINARY,11,2)
    #cue_gauss = cv.adaptiveThreshold(cue,250,cv.ADAPTIVE_THRESH_GAUSSIAN_C, cv.THRESH_BINARY,11,2)
    
    # uget2 counting with countours
    contours, hierarchy = cv.findContours(cue_raw, cv.RETR_LIST, cv.CHAIN_APPROX_NONE)
    #contours, hierarchy = cv.findContours(cue, cv.RETR_LIST, cv.CHAIN_APPROX_NONE)
    
    contour_sizes = []
    
    render = current_col
    for c in contours:
        cv.fillPoly(render, pts=c, color=(0,0,180)) # pumpkin orange
        cv.drawContours(render, c, -1, (0,0,180), thickness=2)
        # contour size 
        area = cv.contourArea(c)
        if area>0:
            contour_sizes.append(area)

    if contour_sizes:
        contour_avg_size = np.mean(contour_sizes)
        contour_stdev= np.std(contour_sizes)
        contour_total_area = np.sum(contour_sizes)
        contour_min_size = np.min(contour_sizes)
        contour_max_size = np.max(contour_sizes)
        contour_median = np.median(contour_sizes)
        contour_crop = stats.trim_mean(contour_sizes, proportiontocut=0.15)
    else:
        contour_avg_size, contour_stdev, contour_total_area, contour_min_size, contour_max_size \
            = 0, 0, 0, 0, 0

    # moving-averaging the count over a second to smooth out the jitters
    tempcount[framenum%60]= len(contours)
        
    #heatmap
    heatmap= heatmap + (COEF_FADE_IN * cue_raw/250)
    heatmap= heatmap - COEF_FADE_OUT
    heatmap= np.clip(heatmap, 0, None)
    heatmapf = np.clip(heatmap, 0, HEATMAP_CEIL) # saturated heatmap, only for display    
    
    # reference value so the normalization stays 'based'
    if version.parse(np.__version__) < version.parse("2.0"):
        heatmapf.itemset((0,0), HEATMAP_CEIL)  # old numpy
    else:
        heatmapf[0][0]= 0.0 # new numpy
    cv.normalize(heatmapf, heatmap_cue, 0, 255, cv.NORM_MINMAX, cv.CV_8UC1)
    heatmap_render = cv.applyColorMap(heatmap_cue, cmapy.cmap('nipy_spectral'))
    
    # current presence
    cmoments= cv.moments(cue_raw, binaryImage=True) 
    mass= cmoments["m00"]
    if (mass==0):
        mass=1
    cmx = int(cmoments["m10"] / mass)
    cmy = int(cmoments["m01"] / mass)
    #cv.circle(render, (cmx,cmy), 4, (240,0,0), -1)
    # cumulative heatmap
    hmoments= cv.moments(heatmap)
    hmass= hmoments["m00"]
    if (hmass==0):
        hmass=1
    hmx = int(hmoments["m10"] / hmass)
    hmy = int(hmoments["m01"] / hmass)
    cv.circle(heatmap_render, (cmx,cmy), 4, (0,240,0), -1)
    
    # if (framenum%60==0):
    #     print(f'{framenum/60:.3f},{len(contours)},{np.min(heatmap)},{np.max(heatmap)},{cmx},{cmy},{hmx},{hmy},{int(framenum/60)},{np.average(tempcount)},{ret}')
    #     tempcount = np.zeros(60, dtype=np.uint)
    # else:
    # print(f'{framenum/60:.3f},{len(contours)},{np.min(heatmap):.2f},{np.max(heatmap):.2f},{cmx},{cmy},{hmx},{hmy},{ret:.0f}')
    print(f'{framenum/60:.3f},{len(contours)},{len(contour_sizes)},{contour_avg_size:.2f},{contour_stdev:.2f},{contour_median:.2f},{contour_crop:.2f},{contour_total_area:.0f},{contour_min_size:.0f},{contour_max_size:.0f},{cmx},{cmy},{hmx},{hmy},{threshold_value:.0f}')
    
    framenum= framenum+1
    
    #cv.imshow("mask", mask)
    #cv.imshow("ref", ref)
    #cv.imshow("cue", cue)
    #cv.imshow("deteksi", render)
    #cv.imshow("heatmap", heatmap_render)
    #cv.imshow("mask", mask)
    #key = cv.waitKey(1) & 0xff
    
    #vid_cue.write(render)
    #vid_heat.write(heatmap_render)
    #thre = cv.cvtColor(cue_raw, cv.COLOR_GRAY2BGR)
    #vid_thre.write(thre)
    
    # if framenum==1 or framenum%180==0:
    #     cv.imwrite("ref"+str(framenum)+".png", ref)
        
    # print(framenum)
    if key==27:
        quit()
    elif key==ord('s'): # mostly for in-time debugging
        print("save {}".format(framenum))
        cv.imwrite("cue"+str(framenum)+".png", cue)
        cv.imwrite("det"+str(framenum)+".png", cue_raw)
        cv.imwrite("det2"+str(framenum)+".png", render)
        cv.imwrite("ref"+str(framenum)+".png", ref)
    elif key==ord('a'):
        threshold_value = threshold_value -1
        print("threshold: "+str(threshold_value))
    elif key==ord('d'):
        threshold_value = threshold_value +1
        print("threshold: "+str(threshold_value))
    elif key==ord('r'): # reset video from the beginning
        vid_cue.release()
        vid_heat.release()
        vid_cue  = ffmpegcv.VideoWriter(sys.argv[4], 'h264', 60, (width,height))
        vid_heat = ffmpegcv.VideoWriter(sys.argv[5], 'h264', 60, (width,height))
        vid_thre = ffmpegcv.VideoWriter(sys.argv[6], 'h264', 60, (width,height))
        framenum= 0
        cap.set(cv.CAP_PROP_POS_FRAMES, float(0.0))
        
print("end of processing")
cap.release
vid_cue.release
vid_heat.release
