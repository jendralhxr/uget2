# python trackandcount.py input.mp4 0 24000000000000 cue.mp4 heatmap.mp4 thre.mp4

import sys
import cv2 as cv
import numpy as np
import cmapy
import ffmpegcv
from scipy import stats

COEF_FADE_IN = 1.00
COEF_FADE_OUT = 0.90
HEATMAP_CEIL = COEF_FADE_IN * 60.0 # persistence presence is acknowledges if blob persists for at least 1 second
UI_REFRESH_INTERVAL = 5  # Update preview windows every N frames for massive speedup
threshold_value = 13

window_name = "uget2"
cv.namedWindow(window_name)

cap = cv.VideoCapture(sys.argv[1])
width = int(cap.get(cv.CAP_PROP_FRAME_WIDTH))
height = int(cap.get(cv.CAP_PROP_FRAME_HEIGHT))
fps = cap.get(cv.CAP_PROP_FPS)
frame_length = int(cap.get(cv.CAP_PROP_FRAME_COUNT))
print(f"input video is: {width}x{height} @{fps} {frame_length}")

startframe = int(sys.argv[2])
lastframe = int(sys.argv[3])
cap.set(cv.CAP_PROP_POS_FRAMES, float(startframe))

# Pre-allocate arrays and lookup tables outside the loop
heatmap = np.zeros((height, width), dtype=np.float32)
heatmapf = np.zeros((height, width), dtype=np.float32)
heatmap_cue = np.full((height, width), 255, dtype=np.uint8)
cue_scaled = np.zeros((height, width), dtype=np.float32)
colormap_lut = cmapy.cmap('nipy_spectral')
fade_scale = np.float32(COEF_FADE_IN / 250.0)

mask_col = np.full((height, width, 3), 255, dtype=np.uint8)
mask = np.full((height, width), 255, dtype=np.uint8)
mask_points = []

ret, current_col = cap.read()
if not ret:
    print("Error: Could not read initial frame.")
    sys.exit(1)
ref = cv.cvtColor(current_col, cv.COLOR_BGR2GRAY)

def mouse_callback(event, x, y, flags, param):
    if event == cv.EVENT_LBUTTONDOWN:
        mask_points.append((x, y))
        cv.circle(mask_col, (x, y), 4, (0, 200, 0), -1)
        if len(mask_points) > 2:
            mask_contour = np.array(mask_points)
            cv.fillPoly(mask_col, pts=[mask_contour], color=(0, 0, 0))
            cv.fillPoly(mask, pts=[mask_contour], color=0)

cv.setMouseCallback(window_name, mouse_callback)

# Interactive mask setup
key = ord('p')
while key != ord('s'):
    cv.imshow(window_name, cv.bitwise_and(current_col, mask_col))
    key = cv.waitKey(1) & 0xFF
    if key == 27:
        cap.release()
        cv.destroyAllWindows()
        sys.exit(0)
    elif key == ord('c'):
        mask_points.clear()
        mask_col.fill(255)
        mask.fill(255)
    elif key == ord('s'):
        cv.setMouseCallback(window_name, lambda *args: None)
        cv.destroyAllWindows()
        vid_cue = ffmpegcv.VideoWriter(sys.argv[4], 'h264')
        vid_heat = ffmpegcv.VideoWriter(sys.argv[5], 'h264')
        vid_thre = ffmpegcv.VideoWriter(sys.argv[6], 'h264')
        break

# Buffer stdout lines in memory
log_buffer = [
    "time,count,avg_size,stdev_size,median_size,trimmed_mean,total_area,min_size,max_size,detection_cx,detection_cy,heatmap_cx,heatmap_cy,threshold"
]

# --- Main Processing Loop ---
framenum = startframe
while (framenum < lastframe) and (framenum < frame_length - 1):
    ret, current_col = cap.read()
    if not ret:
        break

    current = cv.cvtColor(current_col, cv.COLOR_BGR2GRAY)
    
    # In-place maximum update for reference background
    np.maximum(ref, current, out=ref)
    
    # Background subtraction & thresholding
    cue = cv.absdiff(current, ref)
    thresh_val, cue_raw = cv.threshold(cue, 0, 250, cv.THRESH_TRIANGLE)
    cv.bitwise_and(cue_raw, mask, dst=cue_raw)
    
    # CHAIN_APPROX_SIMPLE is much faster and preserves exact contour areas
    contours, _ = cv.findContours(cue_raw, cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)
    
    # Batch draw all contours in C++ rather than looping in Python
    render = current_col
    if contours:
        cv.drawContours(render, contours, -1, (0, 0, 180), thickness=cv.FILLED)
        cv.drawContours(render, contours, -1, (0, 0, 180), thickness=2)
        
        # Vectorized area statistics
        areas = np.array([cv.contourArea(c) for c in contours], dtype=np.float64)
        valid_areas = areas[areas > 0]
    else:
        valid_areas = np.empty(0, dtype=np.float64)

    if valid_areas.size > 0:
        contour_avg_size = np.mean(valid_areas)
        contour_stdev = np.std(valid_areas)
        contour_total_area = np.sum(valid_areas)
        contour_min_size = np.min(valid_areas)
        contour_max_size = np.max(valid_areas)
        contour_median = np.median(valid_areas)
        contour_crop = stats.trim_mean(valid_areas, proportiontocut=0.15)
    else:
        contour_avg_size = contour_stdev = contour_total_area = 0.0
        contour_min_size = contour_max_size = contour_median = contour_crop = 0.0

    # In-place heatmap math (avoids temporary array allocations)
    np.multiply(cue_raw, fade_scale, out=cue_scaled, casting='unsafe')
    np.add(heatmap, cue_scaled, out=heatmap)
    np.subtract(heatmap, COEF_FADE_OUT, out=heatmap)
    np.clip(heatmap, 0.0, None, out=heatmap)
    
    # Display heatmap saturation & reference anchor
    np.clip(heatmap, 0.0, HEATMAP_CEIL, out=heatmapf)
    heatmapf[0, 0] = HEATMAP_CEIL  # Fixed: consistently anchors normalization ceiling
    cv.normalize(heatmapf, heatmap_cue, 0, 255, cv.NORM_MINMAX, cv.CV_8UC1)
    heatmap_render = cv.applyColorMap(heatmap_cue, colormap_lut)
    
    # Current presence moments
    cmoments = cv.moments(cue_raw, binaryImage=True)
    mass = cmoments["m00"] if cmoments["m00"] != 0 else 1.0
    cmx = int(cmoments["m10"] / mass)
    cmy = int(cmoments["m01"] / mass)
    
    # Cumulative heatmap moments
    hmoments = cv.moments(heatmap)
    hmass = hmoments["m00"] if hmoments["m00"] != 0 else 1.0
    hmx = int(hmoments["m10"] / hmass)
    hmy = int(hmoments["m01"] / hmass)
    
    cv.circle(heatmap_render, (cmx, cmy), 4, (0, 240, 0), -1)
    
    # Append to stdout buffer
    log_buffer.append(
        f"{framenum/60:.3f},{valid_areas.size},{contour_avg_size:.2f},{contour_stdev:.2f},"
        f"{contour_median:.2f},{contour_crop:.2f},{contour_total_area:.0f},"
        f"{contour_min_size:.0f},{contour_max_size:.0f},{cmx},{cmy},{hmx},{hmy},{thresh_val:.0f}"
    )
    
    # Throttle GUI updates to eliminate X11/Win32 rendering bottlenecks
    # if framenum % UI_REFRESH_INTERVAL == 0:
    #     cv.imshow("ref", ref)
    #     cv.imshow("cue", cue)
    #     cv.imshow("deteksi", render)
    #     cv.imshow("heatmap", heatmap_render)
    #     key = cv.waitKey(1) & 0xFF
        
    #     if key == 27:
    #         break
    #     elif key == ord('s'):
    #         cv.imwrite(f"cue{framenum}.png", cue)
    #         cv.imwrite(f"det{framenum}.png", cue_raw)
    #         cv.imwrite(f"ref{framenum}.png", ref)
    #     elif key == ord('a'):
    #         threshold_value -= 1
    #     elif key == ord('d'):
    #         threshold_value += 1
    #     elif key == ord('r'):
    #         vid_cue.release()
    #         vid_heat.release()
    #         vid_thre.release()
    #         vid_cue = ffmpegcv.VideoWriter(sys.argv[4], 'h264', 60, (width, height))
    #         vid_heat = ffmpegcv.VideoWriter(sys.argv[5], 'h264', 60, (width, height))
    #         vid_thre = ffmpegcv.VideoWriter(sys.argv[6], 'h264', 60, (width, height))
    #         framenum = 0
    #         cap.set(cv.CAP_PROP_POS_FRAMES, 0.0)
    #         continue

    framenum += 1

# Flush entire log buffer at once
sys.stdout.write("\n".join(log_buffer) + "\n")
sys.stdout.flush()

# Properly invoke cleanup methods
cap.release()
vid_cue.release()
vid_heat.release()
vid_thre.release()
cv.destroyAllWindows()
