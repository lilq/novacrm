/** GPS 定位采集（跟进/拜访的真实性验证：在哪、什么时候——TECH §4.8/§4.6）。 */
import { useCallback, useState } from "react";

export interface GeoState {
  lat: number | null;
  lng: number | null;
  error: string | null;
  loading: boolean;
}

/** 浏览器定位。Web 端 navigator.geolocation；APP 端（RN）用自带 Geolocation 同语义。 */
export function useGeoLocation() {
  const [geo, setGeo] = useState<GeoState>({ lat: null, lng: null, error: null, loading: false });

  const locate = useCallback(() => {
    if (!("geolocation" in navigator)) {
      setGeo((g) => ({ ...g, error: "浏览器不支持定位" }));
      return;
    }
    setGeo((g) => ({ ...g, loading: true, error: null }));
    navigator.geolocation.getCurrentPosition(
      (pos) => setGeo({ lat: pos.coords.latitude, lng: pos.coords.longitude, error: null, loading: false }),
      (err) => setGeo((g) => ({ ...g, error: err.message === "User denied Geolocation" ? "定位权限被拒绝" : "定位失败", loading: false })),
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 30000 }
    );
  }, []);

  return { geo, locate };
}
