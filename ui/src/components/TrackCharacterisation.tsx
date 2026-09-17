/**
 * The measured descent track, for when containment geometry is unavailable.
 *
 * Every value is projected by the API (`track_bearing_median_deg`,
 * `downrange_min_m`, `downrange_max_m`); this component formats them and derives
 * nothing. Metres to kilometres is a unit rendering choice, not a computed
 * conclusion.
 *
 * When any of the three is absent the whole block is absent. A track cannot be
 * half-characterised, and a zero or a placeholder bearing would read as a
 * measurement that was never made.
 *
 * Nothing here may state a conclusion that depends on data this component was
 * not given. An earlier version asserted that "every intercept falls outside"
 * the declared P3 corridor -- true today, but it rests on the P4/P3 comparison,
 * not on these three fields, so it would keep rendering after becoming false if
 * the corridor changed while the track remained available. That is precisely the
 * stale-claim failure the derived-caveat design exists to prevent.
 */
export function TrackCharacterisation({
  bearingMedianDeg,
  downrangeMinM,
  downrangeMaxM,
}: {
  bearingMedianDeg: number | null;
  downrangeMinM: number | null;
  downrangeMaxM: number | null;
}): JSX.Element | null {
  if (bearingMedianDeg === null || downrangeMinM === null || downrangeMaxM === null) {
    return null;
  }

  return (
    <div className="wb-callout">
      <p className="wb-section-header">WHAT WE CAN SAY WITHOUT GEOMETRY</p>
      <table className="wb-table wb-table--dense">
        <tbody>
          <tr>
            <td className="wb-record__key">Track</td>
            <td>
              <span className="wb-num">{(downrangeMinM / 1000).toFixed(0)}</span>
              {" – "}
              <span className="wb-num">{(downrangeMaxM / 1000).toFixed(0)}</span>
              {" km down-track, median bearing "}
              <span className="wb-num">{bearingMedianDeg.toFixed(1)}</span>°
            </td>
          </tr>
          <tr>
            <td className="wb-record__key">Implication</td>
            <td>
              The descent track is fully characterised even while containment is blocked. To
              contain landings in any target area, the upstream EIP corridor must sit that far
              along the reciprocal of this bearing from it.
            </td>
          </tr>
        </tbody>
      </table>
      <p className="wb-caption">
        Spherical great-circle on a sphere of the WGS-84 semi-major axis, the same convention as
        the kernel&rsquo;s downrange. Not an ellipsoidal geodesic.
      </p>
    </div>
  );
}
