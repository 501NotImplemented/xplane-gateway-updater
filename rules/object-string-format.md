# Object strings WED cannot read (Linear feature 'Object String' needs at least two points)

severity: error
check: object_string_format
keywords: object string' needs at least two points

Fix: Write object strings (.str) the way WED writes them: `BEGIN_POLYGON <idx> <spacing in whole metres> 4`, every point `POLYGON_POINT lon lat ctrl_lon ctrl_lat` (control point = the point itself for a straight string).
