import { Tooltip } from 'antd';
import type { Team } from '../types';
import { fmtScore } from '../lib/format';
import { hasScore, teamStatusMeta } from '../lib/status';

/**
 * 分数单元格：铁律实现处。
 * 有分才显示数字；无分永远显示「无分」+ 原因，绝不用 0 填充。
 */
export function ScoreCell({ team }: { team: Team }) {
  if (hasScore(team)) {
    return <span className="score-value">{fmtScore(team.total)}</span>;
  }
  const meta = teamStatusMeta(team.status);
  const tip = team.error ?? `${meta.label}：尚未出分，不按 0 分计`;
  return (
    <Tooltip title={tip}>
      <span className="noscore">无分</span>
    </Tooltip>
  );
}
