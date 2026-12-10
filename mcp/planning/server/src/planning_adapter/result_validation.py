
import math


def validate_schedule(result):
    works = {work.id: work for work in result.works}
    catalog = {item.id: item for item in result.contractors}
    if len(works) != len(result.works) or len(catalog) != len(result.contractors):
        raise ValueError("duplicate output id")
    for work in result.works:
        if work.finish < work.start:
            raise ValueError("finish precedes start")
        elapsed = (work.finish - work.start).total_seconds() / 86400
        if not math.isclose(elapsed, work.duration_days, abs_tol=1e-9):
            raise ValueError("duration must be elapsed days between start and finish")
        resources = [resource.name for resource in work.resources]
        if len(resources) != len(set(resources)):
            raise ValueError("duplicate assignment resource")
        if work.start.date() < result.project_start_date:
            raise ValueError("work precedes project start")
        if work.contractor_id is None:
            if work.contractor is not None or work.resources:
                raise ValueError("unassigned work must have no contractor or resources")
        elif work.contractor_id not in catalog:
            raise ValueError("unknown contractor reference")
        elif work.contractor != catalog[work.contractor_id].name:
            raise ValueError("contractor display name differs from catalog")
    edge_keys = set()
    for edge in result.edges:
        if edge.predecessor_id not in works or edge.successor_id not in works:
            raise ValueError("unknown edge endpoint")
        if edge.predecessor_id == edge.successor_id:
            raise ValueError("self dependency")
        key = (edge.predecessor_id, edge.successor_id, edge.connection_type)
        if key in edge_keys:
            raise ValueError("duplicate dependency")
        edge_keys.add(key)
    expected_end = max((work.finish.date() for work in result.works), default=None)
    if result.project_end_date != expected_end:
        raise ValueError("project end differs from schedule bounds")
    return result
