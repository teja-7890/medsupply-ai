import { useId } from 'react'
import type { RiskLevel } from '../api'
import { pct, riskLevel, riskWord } from '../api'
import type { MapFacility, Route } from '../types'

const COLORS: Record<RiskLevel, string> = { critical: '#ff5470', warning: '#ffb020', ok: '#22d3a6' }

interface FacilityMapProps {
  facilities?: MapFacility[]
  routes?: Route[]
  height?: number
}

const routeKey = (route: Route): string => `${route.from_id}-${route.to_id}-${route.medicine_id ?? 0}`

/**
 * Facility network drawn as plain SVG from lat/lon (works offline during a live demo).
 * The picture is described for screen readers by a title, a summary and a full list of facilities and transfers.
 */
export default function FacilityMap({ facilities = [], routes = [], height = 300 }: FacilityMapProps) {
  const titleId = useId()
  const descId = useId()
  if (!facilities.length) return null
  const lats = facilities.map((facility) => facility.lat)
  const lons = facilities.map((facility) => facility.lon)
  const [minLat, maxLat, minLon, maxLon] = [Math.min(...lats), Math.max(...lats), Math.min(...lons), Math.max(...lons)]
  const width = 560
  const pad = 46
  const x = (lon: number): number => pad + ((lon - minLon) / (maxLon - minLon || 1)) * (width - 2 * pad)
  const y = (lat: number): number => height - pad - ((lat - minLat) / (maxLat - minLat || 1)) * (height - 2 * pad)
  const byId = new Map(facilities.map((facility) => [facility.id, facility]))
  const atRisk = facilities.filter((facility) => facility.at_risk > 0)
  return (
    <figure className="map-figure">
      <svg viewBox={`0 0 ${width} ${height}`} className="map" role="img" aria-labelledby={`${titleId} ${descId}`}>
        <title id={titleId}>Facility network map</title>
        <desc id={descId}>
          {facilities.length} facilities. {atRisk.length} with a medicine at high stockout risk:{' '}
          {atRisk.map((facility) => facility.name).join(', ') || 'none'}. {routes.length} proposed transfers.
        </desc>
        <defs>
          <marker
            id="arrow"
            viewBox="0 0 10 10"
            refX="9"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M0 0L10 5L0 10z" fill="#38bdf8" />
          </marker>
        </defs>
        {facilities.map((from) =>
          facilities
            .filter((to) => to.id > from.id)
            .map((to) => (
              <line
                key={`${from.id}-${to.id}`}
                x1={x(from.lon)}
                y1={y(from.lat)}
                x2={x(to.lon)}
                y2={y(to.lat)}
                className="map-edge"
              />
            )),
        )}
        {routes.map((route) => {
          const from = byId.get(route.from_id)
          const to = byId.get(route.to_id)
          if (!from || !to) return null
          const mx = (x(from.lon) + x(to.lon)) / 2
          const my = (y(from.lat) + y(to.lat)) / 2 - 30
          return (
            <g key={routeKey(route)}>
              <path
                d={`M${x(from.lon)} ${y(from.lat)} Q${mx} ${my} ${x(to.lon)} ${y(to.lat)}`}
                className="map-route"
                markerEnd="url(#arrow)"
              />
              <text x={mx} y={my + 10} className="map-route-label">
                {route.quantity} units
              </text>
            </g>
          )
        })}
        {facilities.map((facility) => {
          const level = facility.type === 'WAREHOUSE' ? 'ok' : riskLevel(facility.max_p7)
          const radius =
            facility.type === 'WAREHOUSE' || facility.type === 'DISTRICT_HOSPITAL' ? 9 : facility.type === 'CHC' ? 7 : 6
          return (
            <g key={facility.id}>
              {level === 'critical' && (
                <circle
                  cx={x(facility.lon)}
                  cy={y(facility.lat)}
                  r={radius + 8}
                  fill={COLORS.critical}
                  opacity="0.18"
                  className="pulse"
                />
              )}
              <circle
                cx={x(facility.lon)}
                cy={y(facility.lat)}
                r={radius}
                fill={COLORS[level]}
                stroke="#0b1530"
                strokeWidth="2"
              />
              {facility.type === 'WAREHOUSE' && (
                <rect x={x(facility.lon) - 3} y={y(facility.lat) - 3} width="6" height="6" fill="#0b1530" />
              )}
              <text x={x(facility.lon)} y={y(facility.lat) - radius - 6} className="map-label">
                {facility.code}
              </text>
              {facility.at_risk > 0 && (
                <text x={x(facility.lon)} y={y(facility.lat) + radius + 14} className="map-tag critical">
                  At risk ({facility.at_risk})
                </text>
              )}
              {(facility.donor_units ?? 0) > 0 && (
                <text x={x(facility.lon)} y={y(facility.lat) + radius + 14} className="map-tag ok">
                  Surplus → {facility.donor_units}
                </text>
              )}
            </g>
          )
        })}
      </svg>
      <figcaption className="sr-only">
        <ul>
          {facilities.map((facility) => (
            <li key={facility.id}>
              {facility.name} ({facility.code}): highest 7-day stockout probability {pct(facility.max_p7)},{' '}
              {riskWord(facility.max_p7)}
              {facility.donor_units ? `, sends ${facility.donor_units} units` : ''}.
            </li>
          ))}
          {routes.map((route) => (
            <li key={`t-${routeKey(route)}`}>
              Proposed transfer of {route.quantity} units from {byId.get(route.from_id)?.name} to{' '}
              {byId.get(route.to_id)?.name}.
            </li>
          ))}
        </ul>
      </figcaption>
    </figure>
  )
}
